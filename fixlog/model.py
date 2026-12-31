"""The rules for settings, entries and records, and what follows from them: which changes count, and since when."""

import datetime as dt
import re
from typing import NamedTuple
import unicodedata
import urllib.parse

from .themes import (
    COLOR_SETTINGS,
    COLOR_WORDS,
    THEMES,
    hidden_part,
    light_and_dark,
    setting_that_shows_all,
)


class Problem(Exception):
    """An error whose text is safe to show the user."""


class NotPublicOnGitHub(Problem):
    """GitHub has no public repository, issue or change under this name."""


def need(condition, message):
    if not condition:
        raise Problem(message)


LOGIN_PATTERN = r"[a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?"
REPOSITORY_PATTERN = LOGIN_PATTERN + r"/[a-z0-9_.-]{1,100}"
REF_PATTERN = re.compile(rf"({REPOSITORY_PATTERN})([#!@])([1-9][0-9]*|[0-9a-f]{{40}})\Z")
SHA_PATTERN = re.compile(r"[0-9a-f]{40}\Z")
NUMBER_PATTERN = re.compile(r"[1-9][0-9]*\Z")


def is_login(value):
    return isinstance(value, str) and re.fullmatch(LOGIN_PATTERN, value) is not None


def is_repository_name(value):
    return (
        isinstance(value, str)
        and re.fullmatch(REPOSITORY_PATTERN, value) is not None
        and value.split("/")[1] not in (".", "..")
    )


def ref_parts(ref):
    """The repository, kind and number or SHA of an ID: owner/repo#issue, owner/repo!pull or owner/repo@commit."""
    match = REF_PATTERN.fullmatch(ref) if isinstance(ref, str) else None
    need(
        match
        and is_repository_name(match[1])
        and (
            SHA_PATTERN.fullmatch(match[3])
            if match[2] == "@"
            else NUMBER_PATTERN.fullmatch(match[3])
        ),
        "Invalid artifact ID; use owner/repo#issue, !PR or @full-sha.",
    )
    return match.groups()


def github_url(ref):
    repository, kind, number_or_sha = ref_parts(ref)
    link_part = {"#": "issues", "!": "pull", "@": "commit"}[kind]
    return f"https://github.com/{repository}/{link_part}/{number_or_sha}"


def is_date(value):
    try:
        return dt.date.fromisoformat(value).isoformat() == value
    except (TypeError, ValueError):
        return False


MONTH_NAMES = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def month_number(month):
    """12 for 0001-01, the first month that a date can have, and one more for each month after it."""
    year, month_of_year = map(int, month.split("-"))
    return 12 * year + month_of_year - 1


def month_from_number(number):
    return f"{number // 12:04}-{number % 12 + 1:02}"


def utc_moment(value):
    try:
        moment = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        need(moment.tzinfo is not None, "Invalid timestamp in GitHub response.")
        return moment.astimezone(dt.timezone.utc)
    except (ValueError, AttributeError, OverflowError) as exc:
        raise Problem("Invalid timestamp in GitHub response.") from exc


def utc_day(value):
    return utc_moment(value).date().isoformat()


def is_printable_line(value, maximum_length=240):
    """Whether it is one line of printable characters. One that is too new for this Python, such as an emoji, counts too."""
    return (
        isinstance(value, str)
        and 0 < len(value) <= maximum_length
        and value.strip() == value
        and all(
            character.isprintable() or unicodedata.category(character) == "Cn"
            for character in value
        )
    )


def need_fields(record, required, optional=()):
    need(
        isinstance(record, dict)
        and set(required) <= record.keys() <= set(required) | set(optional),
        "Missing, unknown or malformed record field.",
    )


def without_github_address(text):
    """What follows github.com in a pasted link or clone address, in lowercase and without a closing slash."""
    return re.sub(
        r"^(?:(?:https?://)?(?:www\.)?github\.com/|git@github\.com:)", "", text.strip().lower()
    ).rstrip("/")


def normalize_github_login(text):
    """The login in what people paste: a login, an @login or a profile link."""
    return without_github_address(text).removeprefix("@")


def normalize_repository_name(text):
    """The owner/name in what people paste: a name, a repository link or a clone address ending in .git."""
    return without_github_address(text).removesuffix(".git")


def wildcard_owner(source):
    """The owner's login if a "repositories" value is OWNER/*, which means all their public repositories."""
    owner = source.removesuffix("/*") if isinstance(source, str) and source.endswith("/*") else None
    return owner if is_login(owner) else None


def is_tracked(repository, sources):
    """Whether the "repositories" values name this repository or cover all repositories of its owner."""
    return repository in sources or repository.split("/")[0] + "/*" in sources


def need_tracked_ref(ref, sources, kinds="#!@"):
    """The ID itself, once it is known to be of an allowed kind and in a tracked repository."""
    repository, kind, _ = ref_parts(ref)
    need(kind in kinds, f"{ref} is the wrong kind of link here.")
    need(
        is_tracked(repository, sources),
        f'{ref} is in {repository}, which isn\'t in the "repositories" setting.',
    )
    return ref


def entry_subject(entry):
    """What an entry is about: its issue, or its change if it has no issue."""
    return entry["issue"] if "issue" in entry else entry["change"]


def has_fix_link(entry):
    """Whether the entry links a change as a full or partial fix; a reference is only extra evidence."""
    return any(link["relation"] != "reference" for link in entry["implementations"])


def validated_test_path(value):
    need(isinstance(value, str), "Use a repository-relative test path.")
    path, separator, lines = value.partition("#")
    need(
        is_printable_line(path)
        and not re.search(r"[\\:?%]", path)
        and not {"", ".", ".."}.intersection(path.split("/")),
        "Use a repository-relative test path, not a URL or path traversal.",
    )
    if separator:
        line_range = re.fullmatch(r"L([1-9][0-9]{0,6})(?:-L([1-9][0-9]{0,6}))?", lines)
        need(
            line_range and int(line_range[1]) <= int(line_range[2] or line_range[1]) <= 1_000_000,
            "Use a positive line number or an ascending inclusive range, e.g. #L7-L11.",
        )
    return value


def entry_refs(entry):
    """Every issue and change that an entry names."""
    refs = {entry_subject(entry)}
    for link in entry["implementations"]:
        refs.add(link["ref"])
        if "reverted_by" in link:
            refs.add(link["reverted_by"])
    return refs


def linked_tests(entry):
    """Yield the change, revision and path of each test that an entry links, once each of them is checked."""
    if "tests" in entry or "test_source" in entry:
        test_source, tests = entry.get("test_source"), entry.get("tests")
        need_fields(test_source, ("change", "revision"))
        change, sha = test_source["change"], test_source["revision"]
        need(
            ref_parts(change)[1] in "!@" and isinstance(sha, str) and SHA_PATTERN.fullmatch(sha),
            "Test paths need the exact credited change and revision.",
        )
        need(isinstance(tests, list) and tests, "Supply at least one test path.")
        for path in tests:
            yield change, sha, validated_test_path(path)
    yield from tests_in_earlier_format(entry)


def tests_in_earlier_format(entry):
    """The same for "regression_tests", which release v0.6.0 wrote. There, each test names its own change."""
    regression_tests = entry.get("regression_tests", [])
    need(isinstance(regression_tests, list), "Regression sources must be an array.")
    linked_changes = {link["ref"] for link in entry["implementations"]}
    for regression_test in regression_tests:
        need_fields(regression_test, ("implementation", "revision", "path"), ("lines",))
        change, sha, path = (
            regression_test[name] for name in ("implementation", "revision", "path")
        )
        need(
            isinstance(change, str)
            and change in linked_changes
            and isinstance(sha, str)
            and SHA_PATTERN.fullmatch(sha),
            "The existing source must name a linked implementation and full revision.",
        )
        need(isinstance(path, str) and "#" not in path, "Use a test file path.")
        if "lines" in regression_test:
            lines = regression_test["lines"]
            need(
                isinstance(lines, list)
                and len(lines) == 2
                and all(type(line) is int for line in lines),
                "Use an inclusive range of two positive source line numbers.",
            )
            path += f"#L{lines[0]}-L{lines[1]}"
        yield change, sha, validated_test_path(path)


def test_links_and_stale_paths(entry, snapshot):
    """The entry's test links that fit a credited change, and the paths of the tests whose change moved on."""
    tests = list(linked_tests(entry))
    if not tests:
        return [], []
    credited_revisions = {
        change: facts["sha"] for change, facts in credited_changes(entry, snapshot)
    }
    links, stale_paths = [], []
    for tested_change, sha, path in tests:
        # A pull request and its merge commit are one change, so a test of either is a test of the other.
        changes_at_this_revision = [
            change for change, credited_sha in credited_revisions.items() if credited_sha == sha
        ]
        if changes_at_this_revision:
            change = (
                tested_change
                if tested_change in changes_at_this_revision
                else changes_at_this_revision[0]
            )
            repository, _, _ = ref_parts(change)
            file, separator, lines = path.partition("#")
            links.append(
                (
                    change,
                    path,
                    f"https://github.com/{repository}/blob/{sha}/"
                    f"{urllib.parse.quote(file)}{separator}{lines}",
                )
            )
        else:
            stale_paths.append(path)
    return sorted(links), sorted(stale_paths)


def bug_labels(config):
    """The labels that mark an issue as a bug, in the case that comparisons use."""
    return {label.casefold() for label in config.get("bug_labels", ["bug"])}


def neutral_title(issue):
    """The title of an issue that Fixlog found by itself, as long as nobody typed one: none of GitHub's words."""
    return f"Public issue #{ref_parts(issue)[2]}"


def has_typed_title(entry):
    return entry["title"] != neutral_title(entry_subject(entry))


def automatic_entries(config, snapshot):
    """An entry for each issue whose fix a sync found by itself, by issue.

    Hidden issues and changes are left out, and so are credits that the setting "bug_labels" no longer allows.
    """
    excluded_refs = set(config["exclude"])
    allowed_bug_labels = bug_labels(config)
    entries = {}
    for issue, credit in snapshot.get("auto", {}).items():
        if issue in excluded_refs or credit["ref"] in excluded_refs:
            continue
        if "comment_id" in credit and allowed_bug_labels:
            evidence_fields = {"maintainer_record": credit["comment_id"]}
            relation = "maintainer-link"
        elif credit.get("bug_label") in allowed_bug_labels:
            evidence_fields = {
                "closing_record": credit["event_id"],
                "bug_label": credit["bug_label"],
            }
            relation = "closure"
        else:
            continue
        title_on_github = credit.get("title") if config.get("issue_titles") else None
        entries[issue] = {
            "issue": issue,
            "title": title_on_github or neutral_title(issue),
            **evidence_fields,
            "implementations": [{"ref": credit["ref"], "relation": relation}],
        }
    return entries


def visible_entries(config, snapshot):
    """Yield the user's own entries, then the automatic ones. An issue that has both gets one entry.

    The user's own fix replaces the automatic one. If they linked no fix, the automatic one is added to what they
    wrote, unless they linked that very change as a reference.
    """
    excluded_refs = set(config["exclude"])
    automatic = automatic_entries(config, snapshot)
    for entry in config["entries"]:
        issue_or_change = entry_subject(entry)
        if issue_or_change in excluded_refs:
            continue
        automatic_entry = automatic.pop(issue_or_change, None)
        if automatic_entry is not None and not has_fix_link(entry):
            (automatic_link,) = automatic_entry["implementations"]
            if automatic_link["ref"] not in {link["ref"] for link in entry["implementations"]}:
                entry = {
                    **automatic_entry,  # For its evidence, such as "closing_record".
                    **entry,
                    "title": entry["title"] if has_typed_title(entry) else automatic_entry["title"],
                    "implementations": [automatic_link, *entry["implementations"]],
                }
        yield entry
    yield from automatic.values()


def review_suggestions(config, snapshot):
    """The saved links that the user hasn't linked or excluded, for issues that no entry links a fix to yet."""
    entries = list(visible_entries(config, snapshot))
    fixed_subjects = {entry_subject(entry) for entry in entries if has_fix_link(entry)}
    linked_pairs = {
        (entry_subject(entry), link["ref"])
        for entry in entries
        for link in entry["implementations"]
    }
    excluded_refs = set(config["exclude"])
    return [
        suggestion
        for suggestion in snapshot.get("suggestions", [])
        if suggestion["issue"] not in fixed_subjects
        and (suggestion["issue"], suggestion["ref"]) not in linked_pairs
        and suggestion["issue"] not in excluded_refs
        and suggestion["ref"] not in excluded_refs
    ]


RETIRED_ATTESTATIONS = (
    "This log uses retired independent attestations. No files were changed. "
    "Keep the old log and tool, or see the migration note in GUIDE.md."
)

MOST_MONTHS = 1200


def picture_colors(config):
    """The colors of the pictures in light and in dark: those of the theme, with the user's own in their place."""
    theme_names = [f'"{name}"' for name in THEMES]
    own_color = ' For a color of your own, set "color".'
    need(
        config.get("theme", "github") in list(THEMES),
        f'The "theme" must be {" or ".join(theme_names)}.'
        + (own_color if light_and_dark(config.get("theme")) else ""),
    )
    theme = THEMES[config.get("theme", "github")]
    colors = dict(theme)
    for name, part in COLOR_SETTINGS.items():
        if name not in config:
            continue
        own_colors = light_and_dark(config[name])
        need(
            own_colors,
            f'The "{name}" must be one color, or two with a comma between them: light, then dark. '
            'A color is a code such as "#8250df", in quotes, or one of these words: '
            f"{', '.join(COLOR_WORDS)}.",
        )
        for mode, color in zip(theme, own_colors):
            colors[mode] = colors[mode]._replace(**{part: color})
    for mode in theme:
        part = hidden_part(colors[mode])
        if part:
            [name] = [name for name in COLOR_SETTINGS if COLOR_SETTINGS[name] == part]
            message = (
                f'In {mode} mode, the "{name}" {getattr(colors[mode], part)} can hardly be seen '
                f'on the "background_color" {colors[mode].background}.'
            )
            setting = setting_that_shows_all(colors, theme)
            if setting:
                message += (
                    f' Set "{setting[0]}" to "{setting[1]}", for example. '
                    "The first color is for light mode, the second for dark."
                )
            raise Problem(message)
    return colors


def validated_config(config):
    """Check the settings and entries, and return them."""
    need_fields(
        config,
        ("version", "user", "repositories", "entries", "exclude"),
        (
            "since",
            "bug_labels",
            "months",
            "issue_titles",
            "skip_if_all_commits_by_others",
            "layout",
            "charts",
            "theme",
            *COLOR_SETTINGS,
        ),
    )
    labels = config.get("bug_labels", ["bug"])
    need(
        isinstance(labels, list) and all(is_printable_line(label, 80) for label in labels),
        "Bug labels must be a list of public issue label names.",
    )
    need(len(labels) == len(bug_labels(config)), "Duplicate bug labels.")
    need(
        type(config["version"]) is int and config["version"] == 1,
        'The configuration needs "version": 1.',
    )
    need(is_login(config["user"]), 'The "user" must be a GitHub login in lowercase, without the @.')
    sources = config["repositories"]
    need(
        isinstance(sources, list)
        and all(is_repository_name(source) or wildcard_owner(source) for source in sources)
        and len(set(sources)) == len(sources),
        "Repositories must be unique, lowercase owner/name strings, or owner/* for all public ones of an owner.",
    )
    need(
        "since" not in config or is_date(config["since"]),
        'The "since" date must look like 2026-01-31.',
    )
    need(
        "months" not in config
        or (type(config["months"]) is int and 1 <= config["months"] <= MOST_MONTHS),
        f'The "months" must be a whole number from 1 to {MOST_MONTHS}, such as 12.',
    )
    for name in ("issue_titles", "skip_if_all_commits_by_others", "charts"):
        need(type(config.get(name, False)) is bool, f'The "{name}" must be true or false.')
    need(
        config.get("layout", "table") in ("table", "list", "cards"),
        'The "layout" must be "table", "list" or "cards".',
    )
    picture_colors(config)
    excluded_refs = config["exclude"]
    need(
        isinstance(excluded_refs, list)
        and all(need_tracked_ref(ref, sources) for ref in excluded_refs)
        and len(set(excluded_refs)) == len(excluded_refs),
        "Invalid exclusions.",
    )
    need(isinstance(config["entries"], list), "Entries must be an array.")
    for entry in config["entries"]:
        validate_entry(entry, sources, excluded_refs)
    need(
        len({entry_subject(entry) for entry in config["entries"]}) == len(config["entries"]),
        "Duplicate defect.",
    )
    return config


def validate_entry(entry, sources, excluded_refs):
    """Check one entry: the issue or change it is about, its texts, and the changes and tests it links."""
    need(not isinstance(entry, dict) or "verification" not in entry, RETIRED_ATTESTATIONS)
    need_fields(
        entry,
        ("title", "implementations"),
        (
            "issue",
            "change",
            "description",
            "category",
            "featured",
            "regression_tests",
            "tests",
            "test_source",
        ),
    )
    need(("issue" in entry) != ("change" in entry), "Use exactly one issue or change identifier.")
    issue_or_change = need_tracked_ref(
        entry_subject(entry), sources, "#" if "issue" in entry else "!@"
    )
    need(is_printable_line(entry["title"]), "Invalid title.")
    need(
        is_printable_line(entry.get("description", "-"), 1200)
        and is_printable_line(entry.get("category", "-"), 80),
        "Invalid editorial text.",
    )
    need(type(entry.get("featured", False)) is bool, "Featured must be boolean.")
    need(isinstance(entry["implementations"], list), "Implementations must be an array.")
    is_visible = issue_or_change not in excluded_refs
    linked_changes = set()
    for link in entry["implementations"]:
        need_fields(link, ("ref", "relation"), ("reverted_by",))
        change = need_tracked_ref(link["ref"], sources, "!@")
        need(
            change not in linked_changes and link["relation"] in ("full", "partial", "reference"),
            "Duplicate or invalid implementation relationship.",
        )
        need(
            not is_visible or change not in excluded_refs,
            "This change is linked by a visible record; first remove the link or exclude that record.",
        )
        linked_changes.add(change)
        if "reverted_by" in link:
            revert = need_tracked_ref(link["reverted_by"], sources, "!@")
            need(
                not is_visible or revert not in excluded_refs,
                "This reversal is linked by a visible record; first remove the link or exclude that record.",
            )
            need(
                revert != change and ref_parts(revert)[0] == ref_parts(change)[0],
                "A revert must be a distinct change in the implementation repository.",
            )
    need(
        "issue" in entry or issue_or_change in linked_changes,
        "An issue-less entry must link its own implementation.",
    )
    tests = list(linked_tests(entry))
    need(len(set(tests)) == len(tests), "Duplicate test source.")
    for change, _, _ in tests:
        need_tracked_ref(change, sources, "!@")


class ChangeState(NamedTuple):
    kind: str
    # Whether the saved tip of the default branch holds the change. None: the records may lack that tip.
    on_default_branch: bool | None
    credit_rank: int
    label: str
    description: str


CREDITED_RANK = 7
ISSUE_STATES = {"open", "closed", "reopened"}
# Each state that the records can hold for a pull request (!) or a commit (@). The change with the highest rank gives
# a record its label; only CREDITED_RANK counts as a fix.
CHANGE_STATES = {
    "closed-unmerged": ChangeState("!", None, 2, "Closed without merge", "closed without merge"),
    "open": ChangeState("!", None, 3, "Proposed", "open proposal"),
    "merged-not-contained": ChangeState(
        "!",
        False,
        4,
        "Historical merge only",
        "historically merged; revision absent from the observed default branch",
    ),
    "merged-other": ChangeState(
        "!", None, 4, "Merged into another branch", "merged into another branch"
    ),
    "merged-default": ChangeState(
        "!",
        True,
        CREDITED_RANK,
        "Merged",
        "merged; revision present on the observed default branch",
    ),
    "other": ChangeState("@", False, 4, "Outside default branch", "outside the default branch"),
    "default": ChangeState("@", True, CREDITED_RANK, "On default branch", "on the default branch"),
}
# The rank and label that ranked_changes gives instead: to a change whose revert is on a default branch, and to one that
# is on a default branch itself but doesn't count.
REVERTED = 1, "Reverted"
IN_FORK = 5, "In fork"
IN_ANOTHER_REPOSITORY = 5, "In another repository"
PARTIAL_CONTRIBUTION = 6, "Partial contribution"
STATES_ON_DEFAULT_BRANCH = {
    state for state, meaning in CHANGE_STATES.items() if meaning.on_default_branch
}
STATES_THAT_NEED_A_TIP = {
    state for state, meaning in CHANGE_STATES.items() if meaning.on_default_branch is not None
}


def validate_snapshot(snapshot, *, before_sync=False):
    """Check saved or newly read records on their own; need_snapshot_for compares them with the settings.

    Only GitHub can tell the account ids and the tip of a default branch. A sync reads them again, so before one the
    records may lack any author's id, any tip, or every account id. For anything else they may not.
    """
    need_fields(
        snapshot,
        ("version", "user", "repos", "items", "candidates"),
        (
            "user_id",
            "verified",
            "auto",
            "hidden_credits",
            "suggestions",
            "checked",
            "counted",
            "workflow",
        ),
    )
    need("checked" not in snapshot or is_date(snapshot["checked"]), "Invalid recorded check date.")
    user_id = snapshot.get("user_id")
    need(before_sync or user_id is not None, "Missing numeric account identity; run sync.")
    need(
        user_id is None or type(user_id) is int and user_id > 0,
        "Invalid numeric account identity in the records.",
    )
    need(
        type(snapshot["version"]) is int
        and snapshot["version"] == 1
        and is_login(snapshot["user"]),
        "Unrecognized snapshot version or user.",
    )
    repositories, items, candidates = snapshot["repos"], snapshot["items"], snapshot["candidates"]
    need(
        isinstance(repositories, dict) and all(is_repository_name(name) for name in repositories),
        "Invalid public repository facts.",
    )
    for repository_facts in repositories.values():
        need_fields(repository_facts, ("id", "fork"), ("default_tip",))
        need(
            "default_tip" not in repository_facts
            or isinstance(repository_facts["default_tip"], str)
            and SHA_PATTERN.fullmatch(repository_facts["default_tip"]),
            "Invalid default branch tip.",
        )
        need(
            type(repository_facts["id"]) is int
            and repository_facts["id"] > 0
            and type(repository_facts["fork"]) is bool,
            "Invalid public repository facts.",
        )
    need(isinstance(items, dict), "Invalid observations.")
    for ref, facts in items.items():
        validate_facts(ref, facts, snapshot, before_sync)
    need(
        isinstance(candidates, list)
        and len(candidates) == len(set(candidates))
        and all(need_tracked_ref(ref, repositories) for ref in candidates),
        "Invalid discovery candidates.",
    )
    if "counted" in snapshot:
        counted = snapshot["counted"]
        need(
            isinstance(counted, list)
            and all(isinstance(ref, str) and ref in items for ref in counted)
            and counted == sorted(set(counted)),
            "Invalid saved list of counted records.",
        )
    need("verified" not in snapshot or snapshot["verified"] == {}, RETIRED_ATTESTATIONS)
    credits, suggestions = snapshot.get("auto", {}), snapshot.get("suggestions", [])
    need(
        isinstance(credits, dict) and isinstance(suggestions, list), "Malformed discovery records."
    )
    for issue, credit in credits.items():
        validate_credit(issue, credit, repositories, optional_fields=("title",))
        change_facts, issue_facts = items.get(credit["ref"], {}), items.get(issue, {})
        need(
            change_facts.get("own") is True
            and change_facts.get("state") in STATES_ON_DEFAULT_BRANCH
            and issue_facts.get("state") == "closed"
            and change_facts.get("sha") == credit["revision"],
            "Invalid recorded closure binding.",
        )
    hidden_credits = snapshot.get("hidden_credits", {})
    need(isinstance(hidden_credits, dict), "Malformed discovery records.")
    for issue, credits_of_issue in hidden_credits.items():
        need(
            isinstance(credits_of_issue, list) and credits_of_issue, "Malformed discovery records."
        )
        for credit in credits_of_issue:
            validate_credit(issue, credit, repositories)
        changes = [credit["ref"] for credit in credits_of_issue]
        need(len(changes) == len(set(changes)), "Duplicate hidden credit.")
    suggested_links = set()
    for suggestion in suggestions:
        need_fields(suggestion, ("issue", "ref"))
        issue = need_tracked_ref(suggestion["issue"], repositories, "#")
        change = need_tracked_ref(suggestion["ref"], repositories, "!@")
        need(ref_parts(change)[0] == ref_parts(issue)[0], "Invalid review link suggestion.")
        need((issue, change) not in suggested_links, "Duplicate review link suggestion.")
        suggested_links.add((issue, change))


def validate_facts(ref, facts, snapshot, before_sync):
    """Check what the records say about one issue, pull request or commit."""
    need_tracked_ref(ref, snapshot["repos"])
    repository, kind, number_or_sha = ref_parts(ref)
    need_fields(facts, ("own", "state", "date"), ("author_id", "sha"))
    need(
        before_sync or "author_id" in facts,
        "Missing numeric account identity of an author; run sync.",
    )
    if "author_id" in facts:
        author_id = facts["author_id"]
        is_users_own = author_id is not None and author_id == snapshot.get("user_id")
        need(
            (author_id is None or type(author_id) is int and author_id > 0)
            and facts["own"] is is_users_own,
            "Recorded account attribution does not match the author's identity.",
        )
    known_states = (
        ISSUE_STATES
        if kind == "#"
        else {state for state, meaning in CHANGE_STATES.items() if meaning.kind == kind}
    )
    need(
        type(facts["own"]) is bool and facts["state"] in known_states and is_date(facts["date"]),
        "Invalid artifact facts.",
    )
    need(
        "sha" not in facts or isinstance(facts["sha"], str) and SHA_PATTERN.fullmatch(facts["sha"]),
        "Invalid revision.",
    )
    need(kind != "@" or facts.get("sha") == number_or_sha, "Commit identity mismatch.")
    need(
        before_sync
        or facts["state"] not in STATES_THAT_NEED_A_TIP
        or "default_tip" in snapshot["repos"][repository],
        "Missing default branch comparison; run sync.",
    )
    is_commit_or_merged = kind == "@" or facts["state"].startswith("merged-")
    need(
        ("sha" in facts) == is_commit_or_merged,
        "Unexpected or missing implementation revision in saved record.",
    )


def validate_credit(issue, credit, repositories, optional_fields=()):
    """Check a credit that Fixlog gave without the user, apart from what the records say of its issue and its change."""
    repository, _, _ = ref_parts(need_tracked_ref(issue, repositories, "#"))
    comes_from_comment = isinstance(credit, dict) and "comment_id" in credit
    need_fields(
        credit,
        ("ref", "revision", "event_id", "comment_id" if comes_from_comment else "bug_label"),
        optional_fields,
    )
    need("title" not in credit or is_printable_line(credit["title"]), "Invalid saved issue title.")
    change = need_tracked_ref(credit["ref"], repositories, "!" if comes_from_comment else "!@")
    need(
        ref_parts(change)[0] == repository
        and not repositories[repository]["fork"]
        and isinstance(credit["revision"], str)
        and SHA_PATTERN.fullmatch(credit["revision"])
        and type(credit["event_id"]) is int
        and credit["event_id"] > 0,
        "Invalid recorded closure binding.",
    )
    if comes_from_comment:
        need(
            type(credit["comment_id"]) is int and credit["comment_id"] > 0,
            "Invalid recorded maintainer link.",
        )
    else:
        need(
            is_printable_line(credit["bug_label"], 80)
            and credit["bug_label"] == credit["bug_label"].casefold(),
            "Invalid recorded bug label.",
        )


def validate_saved_records(records, *, before_sync=False):
    """Check what data/records.json held. A refusal names that file, so that nobody looks in the settings."""
    try:
        validate_snapshot(records, before_sync=before_sync)
    except Problem as exc:
        raise Problem(f"data/records.json: {exc}") from None
    except (KeyError, TypeError, ValueError, AttributeError):
        raise Problem("data/records.json: missing, unreadable or malformed input.") from None


def need_snapshot_for(config, snapshot):
    """Check the records, and that they belong to the user and the repositories in the settings."""
    validate_saved_records(snapshot)
    need(snapshot["user"] == config["user"], "Snapshot belongs to another configuration.")
    need(
        all(is_tracked(repository, config["repositories"]) for repository in snapshot["repos"])
        and all(
            source in snapshot["repos"] or wildcard_owner(source)
            for source in config["repositories"]
        ),
        "Repository selection changed: sync before building.",
    )


def ranked_changes(entry, snapshot):
    """Yield the rank, label, ID and facts of each change that the user made and that the entry links as a fix."""
    items = snapshot["items"]
    entry_repository, _, _ = ref_parts(entry_subject(entry))
    for link in entry["implementations"]:
        change, relation = link["ref"], link["relation"]
        facts = items.get(change)
        need(facts is not None, "Missing refreshed implementation; run sync.")
        if relation == "reference" or not facts["own"]:
            continue
        state = CHANGE_STATES[facts["state"]]
        rank, label = state.credit_rank, state.label
        change_repository, _, _ = ref_parts(change)
        revert = link.get("reverted_by")
        need(revert is None or revert in items, "Missing refreshed revert; run sync.")
        if revert is not None and items[revert]["state"] in STATES_ON_DEFAULT_BRANCH:
            rank, label = REVERTED
        elif rank == CREDITED_RANK:
            if snapshot["repos"][change_repository]["fork"]:
                rank, label = IN_FORK
            elif change_repository != entry_repository:
                rank, label = IN_ANOTHER_REPOSITORY
            elif relation == "partial":
                rank, label = PARTIAL_CONTRIBUTION
        yield rank, label, change, facts


def credited_changes(entry, snapshot):
    """The linked changes that count as the user's fixes now, each with its facts."""
    need(entry_subject(entry) in snapshot["items"], "Missing refreshed subject; run sync.")
    return (
        (change, facts)
        for rank, _, change, facts in ranked_changes(entry, snapshot)
        if rank == CREDITED_RANK
    )


def label_and_date(entry, snapshot):
    """The label and date of the user's highest-ranked change, or of the entry's own subject if none qualifies."""
    issue_or_change = entry_subject(entry)
    subject_facts = snapshot["items"].get(issue_or_change)
    need(subject_facts is not None, "Missing refreshed subject; run sync.")
    label_without_change = (
        "Reported"
        if "issue" in entry and subject_facts["own"]
        else "No attributable implementation"
    )
    ranked_labels = [(0, subject_facts["date"], label_without_change)]
    ranked_labels.extend(
        (rank, facts["date"], label) for rank, label, _, facts in ranked_changes(entry, snapshot)
    )
    _, date, label = max(ranked_labels)
    return label, date
