"""Which change fixed an issue: from GitHub's own record of the closing, or from the user's comment that reports it."""

from collections import defaultdict
import re
import sys

from .model import (
    NotPublicOnGitHub,
    Problem,
    REPOSITORY_PATTERN,
    SHA_PATTERN,
    STATES_ON_DEFAULT_BRANCH,
    bug_labels,
    entry_subject,
    github_url,
    has_fix_link,
    need,
    ref_parts,
    utc_moment,
)

CLOSING_WORD_PATTERN = r"(?:fix(?:es|ed)?|clos(?:e|es|ed)|resolv(?:e|es|ed))"
ISSUE_NUMBER_PATTERN = r"[1-9][0-9]*"
ISSUE_LINK_PATTERN = (
    rf"(?a:https://github\.com/(?P<linked_repository>{REPOSITORY_PATTERN})/issues/|(?P<repository>{REPOSITORY_PATTERN})?#)"
    rf"(?P<number>{ISSUE_NUMBER_PATTERN})"
)
CLOSING_WORDS = re.compile(
    rf"\b(?P<partial>(?:partially|partly)\s+)?{CLOSING_WORD_PATTERN}\b:?\s+"
    rf"{ISSUE_LINK_PATTERN}(?![\w/-])",
    re.IGNORECASE,
)
REFS_LINE = re.compile(
    rf"(?im)^refs?\s+(#{ISSUE_NUMBER_PATTERN}(?:(?:,\s*(?:and\s+)?|\s+and\s+)#{ISSUE_NUMBER_PATTERN})*)(?=[.;\s]|$)"
)
PARTIAL_LINK = re.compile(
    rf"\b(?:partial\s+(?:coverage\s+of|fix\s+for)|(?:partially|partly)\s+{CLOSING_WORD_PATTERN})\b:?\s+"
    rf"{ISSUE_LINK_PATTERN}\b",
    re.IGNORECASE,
)
PULL_URL = re.compile(r"https://github\.com/[^/\s]+/[^/\s]+/pull/[1-9][0-9]*")
PARTIAL_REPORT = re.compile(
    r"\b(?:partial (?:fix|coverage|verification)|(?:partly|partially) (?:fixed|resolved|verified)|"
    r"not (?:fully )?(?:fixed|resolved)|pending verification|still fails)\b",
    re.IGNORECASE,
)

MISSING = object()
COMMIT_FIELD_TYPES = {"commit_id": (str, None), "commit_url": (str, None)}
# The timeline events that a credit can rest on, and the types of the fields read from them. As in GitHub's API
# description, None stands for a field that may be null and MISSING for one that may be left out.
EVENT_FIELD_TYPES = {
    "closed": {**COMMIT_FIELD_TYPES, "actor": ({"id": int}, None)},
    "reopened": {},
    "referenced": COMMIT_FIELD_TYPES,
    "commented": {
        "id": int,
        "user": ({"id": int, "type": str}, None),
        "author_association": str,
        "html_url": str,
        "issue_url": str,
        "body": (str, None, MISSING),
    },
    "cross-referenced": {
        "source": {
            "issue": (
                {
                    "html_url": str,
                    "pull_request": ({"html_url": (str, None)}, None, MISSING),
                    "repository": ({"id": int}, None, MISSING),
                },
                None,
                MISSING,
            )
        }
    },
}

# The timeline names a commit that closed an issue, but not a pull request whose merge did. Only GraphQL names that.
CLOSING_QUERY = """
query($closing: ID!) {
  node(id: $closing) {
    ... on ClosedEvent {
      closable { ... on Issue { url } }
      closer { __typename ... on PullRequest { url } }
    }
  }
}
"""


def has_type(value, expected):
    """Whether a value from GitHub has the expected type: one of several in a tuple, or an object with typed fields."""
    if isinstance(expected, tuple):
        return any(has_type(value, alternative) for alternative in expected)
    if isinstance(expected, dict):
        return isinstance(value, dict) and all(
            has_type(value.get(field, MISSING), field_type)
            for field, field_type in expected.items()
        )
    return value is expected if expected in (None, MISSING) else type(value) is expected


def read_every_page(api, path, description):
    """All items of a list that GitHub hands out in pages of 100. A missing or malformed page is an error."""
    items = []
    for page in range(1, 11):
        page_of_items, has_next_page = api.get(f"{path}?per_page=100&page={page}")
        need(
            isinstance(page_of_items, list)
            and len(page_of_items) <= 100
            and (page_of_items or page == 1 and not has_next_page),
            f"GitHub's list of {description} is malformed or incomplete.",
        )
        items += page_of_items
        if not has_next_page:
            return items
    raise Problem(f"GitHub's list of {description} is too long to read.")


def searchable_text(text):
    """A text from GitHub, or nothing if it is missing or too long to search."""
    return text if isinstance(text, str) and len(text) <= 65536 else ""


def issues_in_refs_lines(repository, text):
    """The issues in lines such as "Refs #3 and #4". A pull request that lists an issue there may not fix it."""
    return {
        repository + hash_and_number
        for issue_list in REFS_LINE.findall(searchable_text(text))
        for hash_and_number in re.findall(rf"#{ISSUE_NUMBER_PATTERN}", issue_list)
    }


def linked_issue(match, repository):
    """The issue that a matched link names; a bare "#3" is one of the repository that the text is from."""
    named_repository = match["linked_repository"] or match["repository"] or repository
    return f"{named_repository.lower()}#{match['number']}"


def issues_after_closing_words(repository, text):
    """The issues in phrases such as "Fixes #3". Fewer forms count than on GitHub, and "partly fixes" doesn't."""
    issues = {
        linked_issue(match, repository)
        for match in CLOSING_WORDS.finditer(searchable_text(text))
        if not match["partial"]
    }
    return {issue for issue in issues if issue.startswith(repository + "#")}


def mentioned_issues(ref, text):
    """The issues that a change's text names, each with whether the text says that the change closes it."""
    repository, kind, _ = ref_parts(ref)
    if kind == "#":
        return {}  # An issue isn't a change, whatever its text says.
    issues_in_refs = issues_in_refs_lines(repository, text) if kind == "!" else set()
    return {
        **dict.fromkeys(issues_in_refs, False),
        **dict.fromkeys(issues_after_closing_words(repository, text), True),
    }


def issue_timeline(api, issue):
    """The issue's latest close with its time, the times of the earlier state changes, and the other events.

    The close is None unless it is the issue's one latest state change. An event with a name that Fixlog doesn't know is
    skipped, because GitHub adds new ones. A malformed event is an error: skipped, it would take a saved credit away.
    """
    repository, _, number = ref_parts(issue)
    state_changes, other_events = {}, []
    events = read_every_page(
        api,
        f"/repos/{repository}/issues/{number}/timeline",
        f"events in the timeline of {issue}",
    )
    for event in events:
        need(isinstance(event, dict), "Invalid issue timeline item.")
        event_name = event.get("event")
        need(
            isinstance(event_name, str)
            and event_name
            and has_type(event, EVENT_FIELD_TYPES.get(event_name, {})),
            "Malformed event in an issue timeline; history was not replaced.",
        )
        if event_name in ("closed", "reopened"):
            event_id = event.get("id")
            need(
                type(event_id) is int and event_id > 0 and event_id not in state_changes,
                "Ambiguous issue timeline; history was not replaced.",
            )
            state_changes[event_id] = utc_moment(event.get("created_at")), event
        elif event_name in EVENT_FIELD_TYPES:
            other_events.append(event)
    if not state_changes:
        return None, (), other_events
    latest_time = max(time for time, _ in state_changes.values())
    latest_changes = [
        (time, event) for time, event in state_changes.values() if time == latest_time
    ]
    if len(latest_changes) != 1 or latest_changes[0][1]["event"] != "closed":
        return None, (), other_events  # Event IDs don't order simultaneous state transitions.
    return (
        latest_changes[0],
        [time for time, _ in state_changes.values() if time != latest_time],
        other_events,
    )


def within_closing_time_tolerance(event_time, issue_closed_at):
    """Whether two times are at most five seconds apart: GitHub stamps an issue and its closing event separately.

    Times this close don't show that the event closed the issue. That comes from issue_timeline: it reads the
    issue's own events and returns the latest close only when no other close or reopening is as late or later.
    """
    return abs((event_time - issue_closed_at).total_seconds()) <= 5


def closing_commit_sha(repository, latest_close, issue_closed_at):
    """The commit in this repository that the latest closing event names, if its time fits the issue's."""
    event_time, event = latest_close
    sha = event.get("commit_id")
    if (
        within_closing_time_tolerance(event_time, issue_closed_at)
        and isinstance(sha, str)
        and SHA_PATTERN.fullmatch(sha)
        and str(event.get("commit_url")).lower()
        == f"https://api.github.com/repos/{repository}/commits/{sha}"
    ):
        return sha
    return None


def read_closing_pull_url(api, issue, closing_event):
    """The address of the pull request whose merge closed the issue, or None if GitHub names none.

    GitHub names none for an issue that somebody closed by hand. A malformed answer is an error: read as "none", it
    would take a saved credit away.
    """
    need(
        has_type(closing_event, {"node_id": str}) and closing_event["node_id"],
        "Malformed event in an issue timeline; history was not replaced.",
    )
    repository, _, number = ref_parts(issue)
    answer = api.graphql(
        CLOSING_QUERY,
        {"closing": closing_event["node_id"]},
        f"{repository}/issues/{number}",
    )
    closing = answer.get("node")
    need(
        has_type(closing, {"closable": {"url": str}, "closer": ({"__typename": str}, None)})
        and closing["closable"]["url"].lower() == github_url(issue),
        "Malformed record of an issue's closing; history was not replaced.",
    )
    closer = closing["closer"]
    if closer is None:
        return None
    is_pull = closer["__typename"] == "PullRequest"
    need(
        closer["__typename"]
        and (not is_pull or has_type(closer, {"url": str}) and PULL_URL.fullmatch(closer["url"])),
        "Malformed record of an issue's closing; history was not replaced.",
    )
    return closer["url"].lower() if is_pull else None


def reports_verified_merge(comment_text, pull, branch, merge_sha):
    """Whether a comment opens with "Verified on `BRANCH` at COMMIT after #PULL." and links that merge commit.

    A comment that calls the fix partial doesn't count, whatever it opens with.
    """
    comment_text = searchable_text(comment_text)
    if PARTIAL_REPORT.search(comment_text):
        return False
    repository, _, number = ref_parts(pull)
    lines = [line for line in comment_text.strip().splitlines() if line.strip()]
    if lines and re.fullmatch(r"#{1,6} .+", lines[0]):
        lines = lines[1:]
    prefix = f"Verified on `{branch}` at "
    if not lines or not lines[0].startswith(prefix):
        return False
    commit_url = re.escape(f"https://github.com/{repository}/commit/{merge_sha}")
    pull_url = re.escape(github_url(pull))
    commit_after_pull = (
        rf"(?:\[(?P<link>[a-f0-9]{{7,40}})\]\({commit_url}\)|(?P<short>[a-f0-9]{{7,40}})) "
        rf"after (?:\[PR #{number}\]\({pull_url}\)|#{number})\.(?:\s|$)"
    )
    match = re.match(commit_after_pull, lines[0][len(prefix) :], re.IGNORECASE)
    if not match or not merge_sha.startswith((match["link"] or match["short"]).lower()):
        return False
    if match["link"]:
        return True
    if any(line.lstrip().startswith(("```", "~~~")) for line in lines[1:]):
        return False
    return any(
        not line.startswith((">", " ", "\t"))
        and re.search(rf"(?:^| · )\[Merge\]\({commit_url}\)(?=$| · )", line, re.IGNORECASE)
        for line in lines[1:]
    )


def is_mention_from_pull(event, pull, repository_id):
    """Whether a timeline event says that this pull request mentioned the issue."""
    if event.get("event") != "cross-referenced":
        return False
    source = event.get("source")
    source_issue = source.get("issue") if isinstance(source, dict) else None
    if not isinstance(source_issue, dict):
        return False
    pull_link, repository = source_issue.get("pull_request"), source_issue.get("repository")
    return (
        isinstance(pull_link, dict)
        and str(pull_link.get("html_url")).lower() == github_url(pull)
        and str(source_issue.get("html_url")).lower() == github_url(pull)
        and isinstance(repository, dict)
        and repository.get("id") == repository_id
    )


def user_comments_before_close(issue, timeline, closed_at, user_id):
    """The user's own comments that were there at the latest close, each with the time of its last known edit.

    A comment from before a reopening, or edited after the close, has no text: it can't report the fix, but it can still
    be newer than a comment that does.
    """
    (closing_event_time, _), earlier_change_times, other_events = timeline
    repository, _, number = ref_parts(issue)
    issue_url = f"https://api.github.com/repos/{repository}/issues/{number}"
    comments = []
    for event in other_events:
        author, comment_id = event.get("user"), event.get("id")
        if (
            event["event"] != "commented"
            or not isinstance(author, dict)
            or author.get("id") != user_id
            or author.get("type") != "User"
            or type(comment_id) is not int
            or comment_id <= 0
            or str(event.get("html_url")).lower()
            != github_url(issue) + f"#issuecomment-{comment_id}"
            or str(event.get("issue_url")).lower() != issue_url
        ):
            continue
        created_at, updated_at = (
            utc_moment(event.get(field)) for field in ("created_at", "updated_at")
        )
        last_moment = min(closing_event_time, closed_at)
        if created_at > last_moment:
            continue
        text_is_known = created_at <= updated_at <= last_moment
        can_report = text_is_known and all(time < created_at for time in earlier_change_times)
        comments.append(
            (
                updated_at if text_is_known else created_at,
                event if can_report else {**event, "body": None},
            )
        )
    return comments


def comments_reporting_pull(issue, pull, pull_facts, pull_details, events, comments):
    """The time and ID of each comment that reports this pull request's merge as the fix of the issue."""
    if not pull_facts["own"] or pull_facts["state"] != "merged-default":
        return []
    repository, _, _ = ref_parts(issue)
    merge_sha = pull_facts["sha"]
    if any(
        linked_issue(match, repository) == issue
        for text in pull_details["title_and_text"]
        for match in PARTIAL_LINK.finditer(searchable_text(text))
    ):
        return []
    merge_url = f"https://api.github.com/repos/{repository}/commits/{merge_sha}"
    if not any(
        event["event"] == "referenced"
        and event.get("commit_id") == merge_sha
        and str(event.get("commit_url")).lower() == merge_url
        for event in events
    ):
        return []
    return [
        (comment_time, comment["id"])
        for comment_time, comment in comments
        if comment_time >= pull_details["merged_at"]
        and comment.get("author_association") == "OWNER"
        and reports_verified_merge(comment.get("body"), pull, pull_details["branch"], merge_sha)
    ]


def github_linked_credit(
    issue, changes, bug_label, latest_close, issue_closed_at, read_change, closing_pull_url
):
    """The credit for the user's one change that GitHub names as what closed the issue, or None.

    The closing event names a commit, or none. If it names none, the merge of a pull request may still have closed the
    issue. The event doesn't say so. closing_pull_url gives the address of that pull request, or None if it isn't known.
    """
    event_time, closing_event = latest_close
    if closing_event["commit_id"] is None:
        closing_sha = None
        pulls = [ref for ref in changes if ref_parts(ref)[1] == "!"]
        if not pulls or not within_closing_time_tolerance(event_time, issue_closed_at):
            return None
        pull_url = closing_pull_url(issue, closing_event)
        changes = [pull for pull in pulls if github_url(pull) == pull_url]
    else:
        closing_sha = closing_commit_sha(ref_parts(issue)[0], latest_close, issue_closed_at)
        if closing_sha is None:
            return None
    named_changes = []
    for ref in changes:
        change_facts, _ = read_change(ref)
        if (
            change_facts
            and change_facts["own"]
            and change_facts["state"] in STATES_ON_DEFAULT_BRANCH
            and (closing_sha is None or change_facts["sha"] == closing_sha)
        ):
            named_changes.append(ref)
    # A pull request and its merge commit are one change. The one pull request gets the credit, or else the one commit.
    for kind in ("!", "@"):
        named_of_this_kind = [ref for ref in named_changes if ref_parts(ref)[1] == kind]
        if len(named_of_this_kind) == 1:
            (credited_change,) = named_of_this_kind
            return {
                "ref": credited_change,
                "revision": read_change(credited_change)[0]["sha"],
                "event_id": closing_event["id"],
                "bug_label": bug_label,
            }
    return None


def maintainer_linked_credit(
    issue, pulls, timeline, issue_closed_at, user_id, repository_id, read_change
):
    """The credit for the one pull request that the user's own newest comment reports as the fix, or None."""
    (_, closing_event), _, other_events = timeline
    closer = closing_event.get("actor")
    if (
        not isinstance(closer, dict)
        or closer.get("id") != user_id
        or closing_event.get("commit_id") is not None
        or closing_event.get("commit_url") is not None
    ):
        return None
    comments = user_comments_before_close(issue, timeline, issue_closed_at, user_id)
    if not comments:
        return None
    reports_by_pull = {}
    for pull in pulls:
        if any(is_mention_from_pull(event, pull, repository_id) for event in other_events):
            pull_facts, pull_details = read_change(pull)
            reports = pull_facts and comments_reporting_pull(
                issue, pull, pull_facts, pull_details, other_events, comments
            )
            if reports:
                reports_by_pull[pull] = reports
    if len(reports_by_pull) != 1:
        return None
    ((pull, reports),) = reports_by_pull.items()
    newest_comment_time = max(comment_time for comment_time, _ in comments)
    newest_comment_ids = {
        comment["id"] for comment_time, comment in comments if comment_time == newest_comment_time
    }
    matching_comment_ids = {
        comment_id for comment_time, comment_id in reports if comment_time == newest_comment_time
    }
    if matching_comment_ids != newest_comment_ids:
        return None
    return {
        "ref": pull,
        "revision": read_change(pull)[0]["sha"],
        "event_id": closing_event["id"],
        "comment_id": min(matching_comment_ids),
    }


def discover_links(
    api,
    config,
    hidden_refs,
    repositories,
    user_id,
    previous_credits,
    possible_links,
    read_once,
):
    """Credit closed issues to the change that closed them. Returns the credits by issue, and the other pairs to suggest.

    possible_links maps an issue to the changes that may have fixed it, each with whether its text or an earlier credit
    names it as closing the issue.
    GitHub's own record of the closing wins over the owner's report in a comment.
    """
    manually_decided_subjects = {
        entry_subject(entry) for entry in config["entries"] if has_fix_link(entry)
    }
    # Pairs the user linked, as a fix or as a reference. Another change can still be credited for the same issue.
    # A pull request stands for the commit that it was merged as too, but the commit doesn't stand for the pull request.
    manually_classified_links = set()
    for entry in config["entries"]:
        subject = entry_subject(entry)
        if subject in hidden_refs:
            continue
        for link in entry["implementations"]:
            manually_classified_links.add((subject, link["ref"]))
            change_facts, _ = read_once(link["ref"])
            if "sha" in change_facts:
                merge_commit = f"{ref_parts(link['ref'])[0]}@{change_facts['sha']}"
                manually_classified_links.add((subject, merge_commit))
    allowed_bug_labels = bug_labels(config)
    links_to_check = defaultdict(dict)
    for issue, changes in possible_links.items():
        for ref, is_named_as_closing in changes.items():
            if (
                issue not in hidden_refs
                and ref not in hidden_refs
                and issue not in manually_decided_subjects
                and (issue, ref) not in manually_classified_links
            ):
                links_to_check[issue][ref] = is_named_as_closing
    previously_credited_links = {
        (issue, credit["ref"]) for issue, credit in previous_credits.items()
    }
    issues_that_need_a_token = set()

    def closing_pull_url(issue, closing_event):
        """The pull request whose merge closed the issue. Without a token, only a saved credit for this closing says it."""
        if api.has_token():
            return read_closing_pull_url(api, issue, closing_event)
        saved_credit = previous_credits.get(issue, {})
        if "bug_label" in saved_credit and saved_credit["event_id"] == closing_event["id"]:
            return github_url(saved_credit["ref"])
        issues_that_need_a_token.add(issue)
        return None

    def credit_for(issue, changes, issue_facts, issue_details):
        repository = repositories[ref_parts(issue)[0]]
        if (
            issue_facts["state"] != "closed"
            or issue_details["reason"] != "completed"
            or repository["fork"]
        ):
            return None
        # GitHub's own record of the closing counts only for an issue with a bug label. The owner's report in a comment
        # also counts if the issue has no label at all, but not if it has only other ones, such as "question". If the
        # setting "bug_labels" is empty, neither counts.
        matching_labels = sorted(issue_details["labels"] & allowed_bug_labels)
        closing_changes, reportable_pulls = [], []
        if matching_labels:
            closing_changes = [
                ref for ref, is_named_as_closing in sorted(changes.items()) if is_named_as_closing
            ]
        if matching_labels or (allowed_bug_labels and not issue_details["labels"]):
            reportable_pulls = [ref for ref in sorted(changes) if ref_parts(ref)[1] == "!"]
        if not closing_changes and not reportable_pulls:
            return None
        timeline = issue_timeline(api, issue)
        latest_close, _, _ = timeline
        if latest_close is None:
            return None

        def read_change(ref):
            try:
                return read_once(ref)
            except NotPublicOnGitHub:
                if (issue, ref) in previously_credited_links:
                    raise
                return None, None

        issue_closed_at = utc_moment(issue_details["closed_at"])
        if closing_changes:
            credit = github_linked_credit(
                issue,
                closing_changes,
                matching_labels[0],
                latest_close,
                issue_closed_at,
                read_change,
                closing_pull_url,
            )
            if credit:
                return credit
        if not reportable_pulls:
            return None
        credit = maintainer_linked_credit(
            issue,
            reportable_pulls,
            timeline,
            issue_closed_at,
            user_id,
            repository["id"],
            read_change,
        )
        if credit and api.has_token():
            _, closing_event = latest_close
            closing_pull = read_closing_pull_url(api, issue, closing_event)
            if closing_pull not in (None, github_url(credit["ref"])):
                return None  # The merge of another pull request closed the issue, not the user after a check.
        return credit

    credits, suggestions = {}, []
    for issue, changes in sorted(links_to_check.items()):
        try:
            issue_facts, issue_details = read_once(issue, optional=True)
        except NotPublicOnGitHub:
            if issue in previous_credits:
                raise
            continue
        if issue_facts is None:
            need(
                issue not in previous_credits,
                "A previously linked subject is no longer an issue; review before refreshing.",
            )
            continue
        credit = credit_for(issue, changes, issue_facts, issue_details)
        if credit:
            credits[issue] = credit
        else:
            suggestions.extend({"issue": issue, "ref": ref} for ref in sorted(changes))
    issues_that_need_a_token -= credits.keys()
    if issues_that_need_a_token:
        number_of_issues = len(issues_that_need_a_token)
        print(
            f"{number_of_issues} closed issue{'s' * (number_of_issues != 1)} may have a fix to count. GitHub says only "
            "with a token which pull request closed an issue: set FIXLOG_GITHUB_TOKEN and sync again.",
            file=sys.stderr,
        )
    return credits, suggestions
