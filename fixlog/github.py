"""Reads GitHub's API, and keeps only checked facts about public repositories."""

from collections import defaultdict
import contextlib
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from .closing import (
    closing_commit_sha,
    discover_links,
    has_type,
    issues_after_closing_words,
    issue_timeline,
    mentioned_issues,
    read_every_page,
)
from .model import (
    NotPublicOnGitHub,
    Problem,
    SHA_PATTERN,
    bug_labels,
    entry_refs,
    entry_subject,
    github_url,
    has_typed_title,
    is_login,
    is_printable_line,
    is_repository_name,
    is_tracked,
    need,
    ref_parts,
    utc_day,
    utc_moment,
    wildcard_owner,
)

# GitHub lists no more commits than this, neither for a comparison nor for a pull request.
MAX_LISTED_COMMITS = 250


def is_limit_used_up(error):
    return error.code in (403, 429) and error.headers.get("X-RateLimit-Remaining") == "0"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def description_of_request(path):
    """What a request was about, for messages: a repository, issue, change or account, never a query or GitHub's text."""
    endpoint, _, query = path.partition("?")
    if endpoint.startswith("/repos/"):
        parts = endpoint.split("/", 4)
        repository = "/".join(parts[2:4])
        if is_repository_name(repository):
            artifact = parts[4] if len(parts) > 4 else ""
            if re.fullmatch(
                r"(?:issues/(?:comments/)?[0-9]+(?:/timeline)?|pulls/[0-9]+(?:/commits)?|commits/[0-9a-f]{40}(?:/pulls)?)",
                artifact,
            ):
                return f"{repository}/{artifact}"
            return repository
    if endpoint in ("/search/issues", "/search/commits"):
        terms = urllib.parse.parse_qs(query).get("q", [""])[0].split()
        for term in terms:
            if term.startswith("repo:") and is_repository_name(term[5:]):
                return term[5:]
            if term.startswith("user:") and is_login(term[5:]):
                return f"{term[5:]}/*"
    if endpoint.startswith("/users/") and is_login(endpoint[7:]):
        return f"account @{endpoint[7:]}"
    return "the requested public object"


class GitHub:
    def __init__(self):
        self._client = urllib.request.build_opener(NoRedirect())

    def ask_with_waits(self, request, request_description):
        """GitHub's answer and its headers.

        If the connection drops, GitHub is briefly unavailable or its search limit is used up, wait and ask again.
        """
        waits_for_outage, waits_for_search_limit = [2, 6], [60]
        while True:
            try:
                with self._client.open(request, timeout=30) as response:
                    data = response.read(16 * 1024 * 1024 + 1)
                    need(
                        len(data) <= 16 * 1024 * 1024,
                        f"GitHub response too large for {request_description}; nothing was published.",
                    )
                    return json.loads(data), response.headers
            except urllib.error.HTTPError as error:
                if error.code in (502, 503, 504):
                    waits = waits_for_outage
                    reason = f"GitHub returned HTTP {error.code} for {request_description}."
                elif (
                    is_limit_used_up(error)
                    and error.headers.get("X-RateLimit-Resource") == "search"
                ):
                    waits = waits_for_search_limit
                    reason = f"GitHub's search limit is used up (reading {request_description})."
                else:
                    raise
                if not waits:
                    raise
            except (OSError, http.client.HTTPException, json.JSONDecodeError, UnicodeDecodeError):
                # The connection dropped. An answer that was cut short isn't valid JSON.
                waits = waits_for_outage
                reason = f"Unable to read a complete GitHub response for {request_description}."
                if not waits:
                    raise
            seconds = waits.pop(0)
            print(f"{reason} Trying again in {seconds} seconds.", file=sys.stderr, flush=True)
            time.sleep(seconds)

    def has_token(self):
        return bool(os.getenv("FIXLOG_GITHUB_TOKEN"))

    def request_json(self, path, request_description, question=None):
        """GitHub's answer and its headers. A question is sent along as JSON."""
        headers = {
            "User-Agent": "Fixlog/0.1",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.has_token():
            headers["Authorization"] = "Bearer " + os.environ["FIXLOG_GITHUB_TOKEN"]
        body = None
        if question is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(question).encode()
        try:
            request = urllib.request.Request(
                "https://api.github.com" + path, data=body, headers=headers
            )
            return self.ask_with_waits(request, request_description)
        except urllib.error.HTTPError as error:
            status_message = f"GitHub returned HTTP {error.code} for {request_description}"
            if error.code in (301, 404, 410) or error.code == 422 and "/commits/" in path:
                raise NotPublicOnGitHub(status_message + ".") from None
            if is_limit_used_up(error):
                raise self.request_limit_problem(request_description) from None
            raise Problem(
                status_message + "; check public access, rate limit or configuration."
            ) from None
        except (OSError, ValueError, http.client.HTTPException) as error:
            raise Problem(
                f"Unable to read a complete GitHub response for {request_description}."
            ) from error

    def request_limit_problem(self, request_description):
        advice = "." if self.has_token() else ", or set FIXLOG_GITHUB_TOKEN for a higher limit."
        return Problem(
            f"GitHub's request limit is used up (reading {request_description}). Nothing was written. "
            f"Try again later{advice} If every sync stops here, set a later 'since' or follow fewer repositories."
        )

    def get(self, path):
        need(path.startswith("/") and not path.startswith("//"), "Invalid API path.")
        answer, headers = self.request_json(path, description_of_request(path))
        has_next_page = any(
            re.search(r';\s*rel="next"(?:;|$)', part.strip())
            for part in headers.get("Link", "").split(",")
        )
        return answer, has_next_page

    def graphql(self, query, variables, request_description):
        """The data that answers a GraphQL query. GitHub answers one only with a token."""
        answer, headers = self.request_json(
            "/graphql", request_description, {"query": query, "variables": variables}
        )
        need(
            isinstance(answer, dict),
            f"Unable to read a complete GitHub response for {request_description}.",
        )
        if answer.get("errors"):  # GitHub reports these with HTTP 200, also beside incomplete data.
            if headers.get("X-RateLimit-Remaining") == "0":
                raise self.request_limit_problem(request_description)
            raise Problem(
                f"GitHub returned an error for {request_description}; "
                "check public access, rate limit or configuration."
            )
        need(
            isinstance(answer.get("data"), dict),
            f"Unable to read a complete GitHub response for {request_description}.",
        )
        return answer["data"]


UNCLEAR_REPOSITORY = "Public repository identity or visibility could not be confirmed."
CHANGED_REPOSITORY = "Repository identity changed; review before replacing history."


def read_public_repository(api, path):
    """GitHub's own private and visibility fields decide, also when a token could read more."""
    answer, _ = api.get(path)
    if isinstance(answer, dict) and answer.get("private") is True:
        raise NotPublicOnGitHub(f"GitHub says that the repository at {path} is private.")
    need(
        isinstance(answer, dict)
        and answer.get("private") is False
        and answer.get("visibility") == "public"
        and is_repository_name(str(answer.get("full_name")).lower())
        and type(answer.get("id")) is int
        and answer["id"] > 0
        and type(answer.get("fork")) is bool
        and isinstance(answer.get("default_branch"), str)
        and bool(answer["default_branch"]),
        UNCLEAR_REPOSITORY,
    )
    return answer


def public_repository(api, repository):
    """GitHub's record of the public repository that has this name."""
    repository_facts = read_public_repository(api, "/repos/" + repository)
    need(repository_facts["full_name"].lower() == repository, UNCLEAR_REPOSITORY)
    return repository_facts


def public_repository_or_none(api, repository):
    try:
        return public_repository(api, repository)
    except NotPublicOnGitHub:
        return None


def author_id(answer, kind):
    """The numeric account id of an artifact's author, or None if GitHub's answer says that no account is known.

    GitHub says so with null and, for a commit, also with an empty object. Any other answer without an id says
    nothing about the author, so it is an error: read as "no account", it would take a saved credit away.
    """
    field = "author" if kind == "@" else "user"
    need(field in answer, "Missing artifact author field.")
    account = answer[field]
    if account is None or kind == "@" and account == {}:
        return None
    need(
        isinstance(account, dict) and type(account.get("id")) is int and account["id"] > 0,
        "Missing the GitHub numeric author identity.",
    )
    return account["id"]


def commits_of_merge(api, repository, merge_sha, parent_shas):
    """The commits that a merge brought in, and the merge itself, or None if GitHub doesn't list all of them."""
    comparison, _ = api.get(f"/repos/{repository}/compare/{parent_shas[0]}...{merge_sha}")
    need(
        has_type(comparison, {"total_commits": int, "commits": list})
        and comparison["total_commits"] > 0
        and len(comparison["commits"]) == min(comparison["total_commits"], MAX_LISTED_COMMITS),
        "Malformed list of the commits in a merge.",
    )
    return comparison["commits"] if comparison["total_commits"] <= MAX_LISTED_COMMITS else None


def commits_of_pull(api, repository, number):
    """The commits in a pull request, or None if there may be more than GitHub lists."""
    commits = read_every_page(
        api, f"/repos/{repository}/pulls/{number}/commits", f"the commits of {repository}!{number}"
    )
    return commits if len(commits) < MAX_LISTED_COMMITS else None


def authors_of_commits(commits):
    """The accounts that wrote the commits, with None for an unknown one. A merge isn't anyone's own work."""
    need(
        all(has_type(commit, {"parents": list}) for commit in commits),
        "Malformed list of commits.",
    )
    return {author_id(commit, "@") for commit in commits if len(commit["parents"]) < 2}


def pulls_merged_as(api, repository, sha):
    """The pull requests whose merge made this commit: a merge commit, a squashed one or the last rebased one."""
    pulls = read_every_page(
        api, f"/repos/{repository}/commits/{sha}/pulls", f"the pull requests of {repository}@{sha}"
    )
    for pull in pulls:
        need(
            has_type(pull, {"number": int, "html_url": str, "merge_commit_sha": (str, None)})
            and pull["html_url"].endswith(f"/pull/{pull['number']}")
            and (
                pull["merge_commit_sha"] is None or SHA_PATTERN.fullmatch(pull["merge_commit_sha"])
            ),
            "Malformed list of a commit's pull requests.",
        )
    return [
        pull
        for pull in pulls
        if pull["merge_commit_sha"] == sha
        # A commit can also be in a pull request of another repository, such as a fork.
        and pull["html_url"].lower() == github_url(f"{repository}!{pull['number']}")
    ]


def with_merge_commits(api, hidden_refs, changes):
    """The hidden refs and, for each hidden pull request, the commit that it was merged as.

    GitHub can name either of the two as what closed an issue, and hiding the pull request means both. The commit can
    matter only if it is one of the changes, so this reads no pull request of a repository without a commit in them.
    """
    repositories = {ref_parts(ref)[0] for ref in changes if ref_parts(ref)[1] == "@"}
    merge_commits = set()
    for hidden_ref in sorted(hidden_refs):
        repository, kind, number = ref_parts(hidden_ref)
        if kind != "!" or repository not in repositories:
            continue
        try:
            pull, _ = api.get(f"/repos/{repository}/pulls/{number}")
        except NotPublicOnGitHub:
            continue  # Such as the number of an issue. Nothing was merged under it.
        need(
            has_type(pull, {"html_url": str, "merged": bool, "merge_commit_sha": (str, None)})
            and pull["html_url"].lower() == github_url(hidden_ref),
            "Malformed answer about a hidden pull request.",
        )
        if pull["merged"]:
            merge_sha = pull["merge_commit_sha"]
            need(
                merge_sha and SHA_PATTERN.fullmatch(merge_sha), "Merged PR lacks a valid revision."
            )
            merge_commits.add(f"{repository}@{merge_sha}")
    return hidden_refs | merge_commits


def change_author_id(api, answer, ref, user_id):
    """The account that a pull request or commit belongs to, or None if no single account is known.

    GitHub makes whoever presses the merge button the author of the merge commit. If the user merged someone else's
    pull request that way, the change is the work of whoever opened it.
    """
    repository, kind, sha = ref_parts(ref)
    author = author_id(answer, kind)
    if kind == "!" or author != user_id:
        return author
    parents = answer.get("parents")
    need(
        isinstance(parents, list)
        and all(
            has_type(parent, {"sha": str}) and SHA_PATTERN.fullmatch(parent["sha"])
            for parent in parents
        ),
        "Malformed list of a commit's parents.",
    )
    if len(parents) < 2:
        return author
    openers = {author_id(pull, "!") for pull in pulls_merged_as(api, repository, sha)}
    if openers:
        return openers.pop() if len(openers) == 1 else None
    # GitHub lists no pull request for many old merges, but the message that it wrote for the button names one. Anyone
    # can write such a message, and the number can be another repository's, so the merge must hold the pull request.
    named_pull = re.match(
        r"Merge pull request #([1-9][0-9]{0,9}) from ", answer["commit"]["message"]
    )
    if not named_pull:
        return author
    parent_shas = [parent["sha"] for parent in parents]
    with contextlib.suppress(NotPublicOnGitHub):
        pull, _ = api.get(f"/repos/{repository}/pulls/{named_pull[1]}")
        need(
            has_type(pull, {"head": dict}) and has_type(pull["head"], {"sha": str}),
            "Malformed pull request.",
        )
        if pull["head"]["sha"] in parent_shas[1:]:
            return author_id(pull, "!")
    commits = commits_of_merge(api, repository, sha, parent_shas)
    authors = authors_of_commits(commits) if commits else set()
    return authors.pop() if len(authors) == 1 else None


def has_only_commits_by_others(api, ref, parents, user_id):
    """Whether every commit in one of the user's changes is by another account.

    A commit without a known account can be the user's, and so can one that GitHub doesn't list. The parents are those
    of a commit. A merge that the user pushed without a pull request holds the commits that it brought in.
    """
    repository, kind, number_or_sha = ref_parts(ref)
    if kind == "!":
        commit_lists = [commits_of_pull(api, repository, number_or_sha)]
    else:
        commit_lists = [
            commits_of_pull(api, repository, pull["number"])
            for pull in pulls_merged_as(api, repository, number_or_sha)
        ]
        if not commit_lists and len(parents) > 1:
            parent_shas = [parent["sha"] for parent in parents]
            commit_lists = [commits_of_merge(api, repository, number_or_sha, parent_shas)]
    if None in commit_lists:
        return False
    authors = {author for commits in commit_lists for author in authors_of_commits(commits)}
    return bool(authors) and not authors & {user_id, None}


def user_id_of(api, login):
    account, _ = api.get("/users/" + login)
    need(
        not isinstance(account, dict) or account.get("type") != "Organization",
        f'"{login}" is an organization, and Fixlog lists one person\'s fixes. Set "user" to that person\'s login.',
    )
    need(
        isinstance(account, dict)
        and str(account.get("login")).lower() == login
        and account.get("type") == "User"
        and type(account.get("id")) is int
        and account["id"] > 0,
        "Unable to establish the profile account identity.",
    )
    return account["id"]


def complete_search(api, endpoint, query, sort):
    """Every item GitHub finds, once each. A search that GitHub cuts short is an error, not a smaller result."""
    items_by_url = {}
    total_count = None
    for page in range(1, 11):
        parameters = urllib.parse.urlencode(
            {"q": query, "sort": sort, "order": "asc", "per_page": 100, "page": page}
        )
        answer, has_next_page = api.get(f"/search/{endpoint}?{parameters}")
        need(
            isinstance(answer, dict)
            and answer.get("incomplete_results") is False
            and type(answer.get("total_count")) is int
            and 0 <= answer["total_count"] < 1000
            and isinstance(answer.get("items"), list)
            and len(answer["items"]) <= 100,
            "Search incomplete or at the API result cap; narrow 'since' and retry. History was not replaced.",
        )
        if total_count is None:
            total_count = answer["total_count"]
        need(total_count == answer["total_count"], "Search changed during pagination; retry.")
        for item in answer["items"]:
            need(isinstance(item, dict), "Malformed search item.")
            items_by_url[str(item.get("html_url")).lower()] = item
        if not has_next_page:
            need(
                len(items_by_url) == total_count,
                "Incomplete search pagination; history was not replaced.",
            )
            return items_by_url
        need(bool(answer["items"]), "Empty intermediate search page.")
    raise Problem("Search pagination exceeded the supported bound.")


def search_scope(source):
    """The search terms for one repository, or for all public ones of an owner."""
    owner = wildcard_owner(source)
    return f"user:{owner} is:public" if owner else f"repo:{source}"


def found_repository(artifact_url, source):
    """The repository in a found item's address, which has to be one that the search asked for."""
    repository = "/".join(artifact_url.removeprefix("https://github.com/").split("/")[:2])
    need(
        is_repository_name(repository) and is_tracked(repository, [source]),
        "Search returned a repository that wasn't asked for.",
    )
    return repository


def search(api, source, user, user_id, kind, since):
    """The user's issues, pull requests or commits in a source, each with its title and text or its commit message."""
    searches_commits = kind == "@"
    extra_terms = "" if searches_commits else (" is:pr" if kind == "!" else " is:issue")
    date_term = {"@": "author-date", "#": "created", "!": "updated"}[kind]
    if since:
        extra_terms += f" {date_term}:>={since}"
    items_by_url = complete_search(
        api,
        "commits" if searches_commits else "issues",
        f"{search_scope(source)} author:{user}{extra_terms}",
        date_term,
    )
    texts_by_ref = {}
    for artifact_url, item in items_by_url.items():
        repository = found_repository(artifact_url, source)
        if searches_commits:
            sha_or_number = item.get("sha")
            need(
                isinstance(sha_or_number, str) and SHA_PATTERN.fullmatch(sha_or_number),
                "Invalid commit result.",
            )
            commit_repository = item.get("repository")
            need(
                isinstance(commit_repository, dict)
                and str(commit_repository.get("full_name")).lower() == repository,
                "Wrong repository in commit search.",
            )
        else:
            number = item.get("number")
            need(
                type(number) is int and number > 0 and ("pull_request" in item) == (kind == "!"),
                "Mismatched issue or pull request result.",
            )
            sha_or_number = str(number)
        ref = repository + kind + sha_or_number
        need(
            artifact_url == github_url(ref) and author_id(item, kind) == user_id,
            "Search returned a different artifact or author; retry.",
        )
        commit = item.get("commit")
        texts_by_ref[ref] = (
            (item.get("title"), item.get("body"))
            if not searches_commits
            else (commit.get("message") if isinstance(commit, dict) else None,)
        )
    return texts_by_ref


def commits_that_closed_bugs(api, source, user_id, allowed_bug_labels, since):
    """The user's commits that GitHub names as closing a bug in a source, as pairs of the issue and the commit.

    An owner's repositories can hold more commits than a search returns, so this starts from the closed bugs.
    """
    if not allowed_bug_labels:
        return []
    labels = ",".join(f'"{label}"' for label in sorted(allowed_bug_labels))
    closed_since = f" closed:>={since}" if since else ""
    closed_bugs = complete_search(
        api,
        "issues",
        f"{search_scope(source)} is:issue is:closed reason:completed label:{labels}{closed_since}",
        "created",
    )
    issues_and_commits = []
    for artifact_url, item in sorted(closed_bugs.items()):
        repository = found_repository(artifact_url, source)
        issue = f"{repository}#{item.get('number')}"
        need(
            artifact_url == github_url(issue),
            "Search returned a different artifact or author; retry.",
        )
        try:
            latest_close, _, _ = issue_timeline(api, issue)
            closing_sha = latest_close and closing_commit_sha(
                repository, latest_close, utc_moment(item.get("closed_at"))
            )
            if not closing_sha:
                continue
            commit, _ = api.get(f"/repos/{repository}/commits/{closing_sha}")
        except NotPublicOnGitHub:
            continue  # Moved, deleted or made private since GitHub built its search index.
        ref = f"{repository}@{closing_sha}"
        if (
            issue in issues_after_closing_words(repository, commit["commit"].get("message"))
            and change_author_id(api, commit, ref, user_id) == user_id
        ):
            issues_and_commits.append((issue, ref))
    return issues_and_commits


def default_branch_tip(api, repository, repository_facts):
    commit, _ = api.get(
        f"/repos/{repository}/commits/"
        + urllib.parse.quote(repository_facts["default_branch"], safe="")
    )
    need(
        isinstance(commit.get("sha"), str) and SHA_PATTERN.fullmatch(commit["sha"]),
        "Missing default branch tip.",
    )
    return commit["sha"]


def is_on_default_branch(api, repository, repository_facts, sha, default_tips):
    """Whether the default branch holds a commit. Keeps the branch's tip in default_tips, for the check at the end."""
    if repository not in default_tips:
        default_tips[repository] = default_branch_tip(api, repository, repository_facts)
    tip = default_tips[repository]
    if sha == tip:
        return True
    comparison, _ = api.get(f"/repos/{repository}/compare/{sha}...{tip}?per_page=1")
    need(
        comparison["base_commit"]["sha"] == sha
        and comparison.get("status") in ("ahead", "behind", "identical", "diverged"),
        "Unable to compare implementation with the default branch.",
    )
    need(
        SHA_PATTERN.fullmatch(comparison["merge_base_commit"]["sha"]) is not None,
        "Incomplete ancestry evidence.",
    )
    included = comparison["status"] in ("ahead", "identical")
    need(
        included == (comparison["merge_base_commit"]["sha"] == sha),
        "Contradictory ancestry evidence.",
    )
    return included


def read_artifact(api, ref, user_id, repository_facts, default_tips, optional=False):
    """What GitHub says now about one issue, pull request or commit.

    Returns the facts that a snapshot saves, and the details that only this sync needs to judge a link.
    With optional, a number that belongs to a pull request instead of an issue gives (None, None).
    """
    repository, kind, number_or_sha = ref_parts(ref)
    endpoint = {"#": "issues", "!": "pulls", "@": "commits"}[kind]
    answer, _ = api.get(f"/repos/{repository}/{endpoint}/{number_or_sha}")
    if optional and kind == "#" and isinstance(answer, dict) and "pull_request" in answer:
        return None, None  # Issue and PR numbers share a namespace.
    need(
        isinstance(answer, dict) and str(answer.get("html_url")).lower() == github_url(ref),
        "Wrong or missing artifact.",
    )
    if kind == "#":
        facts, details = issue_facts(answer, int(number_or_sha))
    elif kind == "!":
        facts, details = pull_request_facts(
            api, answer, repository, int(number_or_sha), repository_facts, default_tips
        )
    else:
        facts, details = (
            commit_facts(api, answer, repository, number_or_sha, repository_facts, default_tips),
            {"parents": answer.get("parents")},
        )
    author = author_id(answer, kind) if kind == "#" else change_author_id(api, answer, ref, user_id)
    return {"own": author == user_id, "author_id": author, **facts}, details


def label_names(issue_answer):
    """The names of an issue's labels, for comparing. GitHub's API description allows a label to be its name alone."""
    need(isinstance(issue_answer.get("labels"), list), "Missing list of issue labels.")
    names = [label if isinstance(label, str) else label["name"] for label in issue_answer["labels"]]
    need(all(names), "Missing name of an issue label.")
    return {name.casefold() for name in names}


def issue_facts(answer, number):
    """What GitHub says about an issue. Its state reason may be null, or a new word that GitHub adds to its list."""
    state, state_reason = answer.get("state"), answer.get("state_reason")
    need(
        answer.get("number") == number
        and "pull_request" not in answer
        and state in ("open", "closed"),
        "Wrong issue identity or state.",
    )
    need(
        state_reason is None or isinstance(state_reason, str) and state_reason,
        "Malformed state reason of an issue.",
    )
    if state == "open" and state_reason == "reopened":
        state = "reopened"
    date = utc_day(answer["closed_at"] if state == "closed" else answer["created_at"])
    return {"state": state, "date": date}, {
        "title": answer.get("title"),
        "reason": state_reason,
        "closed_at": answer.get("closed_at"),
        "labels": label_names(answer),
    }


def commit_facts(api, answer, repository, sha, repository_facts, default_tips):
    need(answer.get("sha") == sha, "Commit identity mismatch.")
    on_default_branch = is_on_default_branch(api, repository, repository_facts, sha, default_tips)
    return {
        "state": "default" if on_default_branch else "other",
        "date": utc_day(answer["commit"]["committer"]["date"]),
        "sha": sha,
    }


def pull_request_facts(api, answer, repository, number, repository_facts, default_tips):
    base = answer["base"]
    need(
        answer.get("number") == number
        and base["repo"]["id"] == repository_facts["id"]
        and base["repo"]["full_name"].lower() == repository
        and isinstance(base.get("ref"), str)
        and answer["state"] in ("open", "closed")
        and type(answer.get("merged")) is bool
        and answer["merged"] == bool(answer["merged_at"]),
        "Pull request integration facts are incomplete.",
    )
    if not answer["merged"]:
        if answer["state"] == "open":
            return {"state": "open", "date": utc_day(answer["created_at"])}, {}
        return {"state": "closed-unmerged", "date": utc_day(answer["closed_at"])}, {}
    merge_sha = answer["merge_commit_sha"]
    need(
        answer["state"] == "closed"
        and isinstance(merge_sha, str)
        and SHA_PATTERN.fullmatch(merge_sha),
        "Merged PR lacks a valid revision.",
    )
    went_into_default_branch = base["ref"] == repository_facts["default_branch"]
    try:
        on_default_branch = is_on_default_branch(
            api, repository, repository_facts, merge_sha, default_tips
        )
    except NotPublicOnGitHub:
        # GitHub finds no comparison if two branches share no commit, such as a separate branch for a website.
        if went_into_default_branch or repository not in default_tips:
            raise
        on_default_branch = False
    if on_default_branch:
        state = "merged-default"
    else:
        state = "merged-not-contained" if went_into_default_branch else "merged-other"
    merged_at = utc_moment(answer["merged_at"])
    return (
        {"state": state, "date": merged_at.date().isoformat(), "sha": merge_sha},
        {
            "merged_at": merged_at,
            "branch": base["ref"],
            "title_and_text": (answer.get("title"), answer.get("body")),
        },
    )


def named_repository_facts(api, repository):
    """GitHub's record of a repository named in the settings or an entry, or an error that says what to do."""
    try:
        return public_repository(api, repository)
    except NotPublicOnGitHub:
        raise Problem(
            f"{repository} isn't public under this name any more. If it was renamed, use the new name in the "
            "settings and entries. If it is gone or private, remove it and its entries. "
            "Nothing was changed."
        ) from None


def search_sources(api, config, user_id):
    """Search GitHub for the user's issues, pull requests and commits.

    Returns the refs that were found, and the links to check: for each issue the changes that mention it, each with
    whether it is named as what closes the issue.
    """
    found_refs, possible_links = set(), defaultdict(dict)
    since = config.get("since")
    for source in sorted(config["repositories"]):
        for kind in "#!" if wildcard_owner(source) else "#!@":
            for ref, texts in search(api, source, config["user"], user_id, kind, since).items():
                found_refs.add(ref)
                for text in texts:
                    for issue, says_it_closes in mentioned_issues(ref, text).items():
                        changes = possible_links[issue]
                        changes[ref] = says_it_closes or changes.get(ref, False)
        if wildcard_owner(source):
            for issue, commit in commits_that_closed_bugs(
                api, source, user_id, bug_labels(config), since
            ):
                found_refs.add(commit)
                possible_links[issue][commit] = True
    return found_refs, possible_links


def saved_repository(api, repository, saved_id):
    """GitHub's record of a repository in the saved records, under the name it has now, or None if it isn't public.

    An old name gives Fixlog no public record, and neither does the name of a private repository. The ID tells the two
    apart, because a repository keeps it when it gets a new name.
    """
    facts_by_name = public_repository_or_none(api, repository)
    if facts_by_name and facts_by_name["id"] == saved_id:
        return facts_by_name
    try:
        facts_by_id = read_public_repository(api, f"/repositories/{saved_id}")
    except NotPublicOnGitHub:
        return facts_by_name
    need(
        facts_by_id["id"] == saved_id and facts_by_id["full_name"].lower() != repository,
        f"GitHub's answers about {repository} contradict each other. Nothing was changed. Try again later.",
    )
    return facts_by_id


def need_new_name_in_settings(config, saved_records, repository, new_name):
    """Stop if a fix would leave the log, or come out of hiding, because the settings use only the old name."""
    refs = set(config["exclude"]).union(*map(entry_refs, config["entries"]))
    sources = config["repositories"]
    if is_tracked(repository, sources) and not is_tracked(new_name, sources):
        refs.update(saved_records.get("auto", {}))
    need(
        all(ref_parts(ref)[0] != repository for ref in refs),
        f'{repository} has a new name: {new_name}. Use the new name in your "repositories" and "exclude" settings '
        "and in your entries. Nothing was changed.",
    )


def with_new_names(saved_records, new_names):
    """The saved records as they would be if each repository had always had its new name."""

    def new_ref(ref):
        repository, kind, number_or_sha = ref_parts(ref)
        return f"{new_names.get(repository, repository)}{kind}{number_or_sha}"

    def new_credit(credit):
        return {**credit, "ref": new_ref(credit["ref"])}

    repositories, items, credits, hidden_credits = (
        saved_records.get(name, {}) for name in ("repos", "items", "auto", "hidden_credits")
    )
    return {
        **saved_records,
        "repos": {new_names.get(name, name): facts for name, facts in repositories.items()},
        "items": {new_ref(ref): facts for ref, facts in items.items()},
        "candidates": [new_ref(ref) for ref in saved_records.get("candidates", [])],
        "auto": {new_ref(issue): new_credit(credit) for issue, credit in credits.items()},
        "hidden_credits": {
            new_ref(issue): [new_credit(credit) for credit in credits_of_issue]
            for issue, credits_of_issue in hidden_credits.items()
        },
    }


def follow_new_names(api, config, saved_records, named_repositories):
    """The saved records under the names that their repositories have now, and what GitHub says about each of these.

    A repository that the settings or a visible entry name keeps that name, because the sync has just read it.
    """
    new_names, facts_by_name = {}, {}
    for repository, saved_facts in sorted(saved_records.get("repos", {}).items()):
        name, repository_facts = repository, None
        if repository not in named_repositories:
            repository_facts = saved_repository(api, repository, saved_facts["id"])
        if repository_facts and repository_facts["full_name"].lower() != repository:
            name = new_names[repository] = repository_facts["full_name"].lower()
            need_new_name_in_settings(config, saved_records, repository, name)
        if is_tracked(name, config["repositories"]):
            need(name not in facts_by_name, CHANGED_REPOSITORY)  # Two repositories for one name.
        facts_by_name[name] = repository_facts
    return with_new_names(saved_records, new_names), facts_by_name


def credits_in_records(saved_records):
    """Pairs of an issue and a credit that an earlier sync gave it.

    An issue can have several: those that were hidden before, and as the last one the credit that counted until now.
    """
    saved_credits = [
        (issue, credit)
        for issue, credits_of_issue in saved_records.get("hidden_credits", {}).items()
        for credit in credits_of_issue
    ]
    return saved_credits + list(saved_records.get("auto", {}).items())


def split_saved_credits(saved_credits, hidden_refs):
    """The saved credits to check again, and those that only wait because the settings hide them."""
    credits_to_check, hidden_credits = [], defaultdict(list)
    for issue, credit in saved_credits:
        if issue in hidden_refs or credit["ref"] in hidden_refs:
            hidden_credits[issue].append({name: credit[name] for name in credit.keys() - {"title"}})
        else:
            credits_to_check.append((issue, credit))
    return credits_to_check, hidden_credits


def need_unchanged_repositories(api, facts_by_repository, default_tips):
    """Ask again for each repository, and for each tip that this sync used: if one changed meanwhile, facts may not fit."""
    for repository, first_facts in facts_by_repository.items():
        current_facts = public_repository(api, repository)
        if repository in default_tips:
            need(
                default_branch_tip(api, repository, current_facts) == default_tips[repository],
                "Default branch moved during synchronization; retry.",
            )
        need(
            all(
                current_facts[name] == first_facts[name]
                for name in ("id", "fork", "default_branch")
            ),
            "Public repository identity or default branch changed during synchronization.",
        )


def collect(api, config, previous=None):
    """The next snapshot, built whole in memory. If GitHub's answers are incomplete, this fails and drops nothing."""
    user = config["user"]
    previous = previous or {}
    user_id = user_id_of(api, user)
    need(
        previous.get("user_id", user_id) == user_id,
        "Profile login now identifies a different account; previous history was not replaced.",
    )
    sources = config["repositories"]
    excluded_refs = set(config["exclude"])
    refs_in_entries, refs_in_hidden_entries = set(), set()
    for entry in config["entries"]:
        if entry_subject(entry) in excluded_refs:
            refs_in_hidden_entries |= entry_refs(entry)
        else:
            refs_in_entries |= entry_refs(entry)
    named_repositories = {source for source in sources if not wildcard_owner(source)}
    named_repositories |= {ref_parts(ref)[0] for ref in refs_in_entries}
    facts_by_repository = {
        repository: named_repository_facts(api, repository)
        for repository in sorted(named_repositories)
    }
    found_refs, possible_links = search_sources(api, config, user_id)
    previous, saved_repositories = follow_new_names(api, config, previous, named_repositories)
    # An earlier credit is a reason to look again, not permission to keep it.
    saved_credits = credits_in_records(previous)
    changes_to_check = {ref for changes in possible_links.values() for ref in changes}
    changes_to_check.update(credit["ref"] for _, credit in saved_credits)
    hidden_refs = with_merge_commits(api, excluded_refs, changes_to_check)
    credits_to_check, hidden_credits = split_saved_credits(saved_credits, hidden_refs)
    for issue, credit in credits_to_check:
        changes = possible_links.setdefault(issue, {})
        if "comment_id" in credit:
            changes.setdefault(credit["ref"], False)
        else:
            changes[credit["ref"]] = True
    previous_credits = dict(credits_to_check)  # If an issue has several, the last one wins.
    # Of an owner's repositories, read only those with a link to check. Forks and private ones can't earn credit.
    linked_repositories = {ref_parts(issue)[0] for issue in possible_links}
    for repository in sorted(linked_repositories - named_repositories):
        if is_tracked(repository, sources):
            if repository in saved_repositories:
                repository_facts = saved_repositories[repository]
            else:
                repository_facts = public_repository_or_none(api, repository)
            if repository_facts and not repository_facts["fork"]:
                facts_by_repository[repository] = repository_facts
    snapshot = {
        "version": 1,
        "user": user,
        "user_id": user_id,
        "repos": {},
        "items": {},
        "candidates": [],
    }
    previous_repositories = previous.get("repos", {})
    repositories_in_hidden_entries = {ref_parts(ref)[0] for ref in refs_in_hidden_entries}
    hidden_repositories = repositories_in_hidden_entries | {
        ref_parts(ref)[0] for ref in excluded_refs
    }
    for repository in sorted(hidden_repositories & previous_repositories.keys()):
        if repository in facts_by_repository:
            continue
        if repository not in repositories_in_hidden_entries and not saved_repositories[repository]:
            # Whatever Fixlog found by itself in a repository leaves the log when it turns private, also if it is hidden.
            for issue in [ref for ref in hidden_credits if ref_parts(ref)[0] == repository]:
                del hidden_credits[issue]
            continue
        # Keep which repository a hidden entry is from. Without it, a new one of the same name would pass for it later.
        saved_facts = previous_repositories[repository]
        snapshot["repos"][repository] = {name: saved_facts[name] for name in ("id", "fork")}
    for repository, repository_facts in facts_by_repository.items():
        need(
            repository not in previous_repositories
            or previous_repositories[repository]["id"] == repository_facts["id"],
            CHANGED_REPOSITORY,
        )
        snapshot["repos"][repository] = {name: repository_facts[name] for name in ("id", "fork")}
    # What an earlier sync found stays a candidate, unless it is hidden now or its repository isn't read any more.
    # Records without an account don't show whose finds these are.
    if previous.get("user_id") == user_id:
        found_refs.update(previous.get("candidates", []))
    snapshot["candidates"] = sorted(
        ref for ref in found_refs - excluded_refs if ref_parts(ref)[0] in facts_by_repository
    )
    default_tips, artifacts_read = {}, {}

    def read_once(ref, *, optional=False):
        if ref not in artifacts_read:
            repository_facts = facts_by_repository[ref_parts(ref)[0]]
            facts, details = read_artifact(
                api, ref, user_id, repository_facts, default_tips, optional
            )
            saved_facts = previous.get("items", {}).get(ref, {})
            if (
                facts
                and facts["state"] == "open"
                and "#" in ref
                and saved_facts.get("state") in ("closed", "reopened")
            ):
                facts["state"] = "reopened"
            artifacts_read[ref] = facts, details
        return artifacts_read[ref]

    for ref in sorted(refs_in_entries):
        snapshot["items"][ref], _ = read_once(ref)
    possible_links_in_read_repositories = {
        issue: changes
        for issue, changes in possible_links.items()
        if ref_parts(issue)[0] in facts_by_repository
    }
    credits, suggestions = discover_links(
        api,
        config,
        hidden_refs,
        facts_by_repository,
        user_id,
        previous_credits,
        possible_links_in_read_repositories,
        read_once,
    )
    if config.get("skip_if_all_commits_by_others"):
        changes_by_others = {
            ref
            for ref in sorted({credit["ref"] for credit in credits.values()})
            if has_only_commits_by_others(api, ref, read_once(ref)[1].get("parents"), user_id)
        }
        credits = {
            issue: credit
            for issue, credit in credits.items()
            if credit["ref"] not in changes_by_others
        }
    issues_with_typed_title = {
        entry_subject(entry) for entry in config["entries"] if has_typed_title(entry)
    }
    for issue, credit in credits.items():
        for ref in (issue, credit["ref"]):
            snapshot["items"][ref], _ = read_once(ref)
        if config.get("issue_titles") and issue not in issues_with_typed_title:
            _, issue_details = read_once(issue)
            title = issue_details["title"]
            need(isinstance(title, str) and title, "Malformed title of an issue.")
            if is_printable_line(title):
                credit["title"] = title
    if credits:
        snapshot["auto"] = credits
    if hidden_credits:
        snapshot["hidden_credits"] = hidden_credits
    if suggestions:
        snapshot["suggestions"] = suggestions
    for repository, tip in default_tips.items():
        snapshot["repos"][repository]["default_tip"] = tip
    need_unchanged_repositories(api, facts_by_repository, default_tips)
    need(user_id_of(api, user) == user_id, "Profile changed during synchronization; retry.")
    return snapshot
