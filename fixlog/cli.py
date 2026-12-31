import argparse
import contextlib
import datetime as dt
import json
import os
from pathlib import Path
import shlex
import sys
import tempfile

from .cards import CARD_FILE_PATTERN, card_files
from .charts import CHART_FILES, OLD_CHART_FILES
from .curation import RELATIONS, config_after_add, config_after_exclude
from .github import GitHub, collect
from .model import (
    Problem,
    credited_changes,
    entry_refs,
    entry_subject,
    github_url,
    is_date,
    visible_entries,
    need,
    need_snapshot_for,
    neutral_title,
    normalize_github_login,
    normalize_repository_name,
    picture_colors,
    ref_parts,
    review_suggestions,
    test_links_and_stale_paths,
    validate_saved_records,
    validate_snapshot,
    validated_config,
)
from .pictures import picture_file
from .render import MARK, MARK_BEFORE_RENAME, cards, charts, render
from .workflow_settings import settings_in_force

# The files of a log, inside its folder.
FIXLOG_JSON, RECORDS, README, LOCK = (
    Path("fixlog.json"),
    Path("data", "records.json"),
    Path("README.md"),
    Path(".fixlog.lock"),
)


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def object_without_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        need(key not in result, "Duplicate JSON key.")
        result[key] = value
    return result


def bytes_or_none(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def parse_fixlog_json(content):
    """What fixlog.json says, or None without the file. Settings can be missing from it, so they aren't checked yet."""
    if content is None:
        return None
    try:
        fixlog_json = json.loads(content, object_pairs_hook=object_without_duplicate_keys)
    except json.JSONDecodeError as exc:
        raise Problem(
            f"fixlog.json isn't valid JSON: line {exc.lineno}, column {exc.colno}: {exc.msg}."
        ) from None
    need(isinstance(fixlog_json, dict), "fixlog.json must hold one JSON object.")
    return fixlog_json


def replace_file(path, content):
    """Put the whole content in place at once, so that an interrupted run leaves the old file."""
    if bytes_or_none(path) == content:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(dir=path.parent)
    temporary_path = Path(temporary_name)
    try:
        with open(descriptor, "wb") as temporary_file:
            temporary_file.write(content)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        temporary_path.chmod(0o644)
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)


@contextlib.contextmanager
def writer_lock(root):
    """Keep other commands from writing to the same log. An interrupted run leaves the lock file behind."""
    lock_file = root / LOCK
    try:
        descriptor = os.open(lock_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise Problem("Another writer may be running. See GUIDE.md for interrupted runs.") from None
    os.close(descriptor)
    try:
        yield
    finally:
        lock_file.unlink(missing_ok=True)


def utc_today():
    return dt.datetime.now(dt.timezone.utc).date().isoformat()


def snapshot_facts_to_compare(snapshot, changes_only):
    """The facts that a sync compares with the saved ones. If any of them differs, it saves the new check.

    Left out are the day of the check and the workflow's settings. Of the tip of a default branch, only whether it is
    saved counts, because other people's commits move it. With changes_only, the list of candidates is left out too.
    """
    left_out = {"checked", "workflow"} | ({"candidates"} if changes_only else set())
    facts = {name: value for name, value in snapshot.items() if name not in left_out}
    facts["repos"] = {
        name: {**repository_facts, "default_tip": "default_tip" in repository_facts}
        for name, repository_facts in snapshot["repos"].items()
    }
    return facts


def activity_on_date(config, snapshot, date):
    lines = [f"Recorded fix activity for {date} UTC (saved observations):"]
    for entry in sorted(visible_entries(config, snapshot), key=entry_subject):
        issue_or_change = entry_subject(entry)
        changes = sorted(
            change for change, facts in credited_changes(entry, snapshot) if facts["date"] == date
        )
        if changes:
            note = (
                f" (issue {snapshot['items'][issue_or_change]['state']})"
                if "issue" in entry
                else ""
            )
            if "maintainer_record" in entry:
                note += " (maintainer-linked)"
            lines.append(f"{issue_or_change} | {entry['title']}{note}")
            for change in changes:
                date_meaning = (
                    "PR merge date"
                    if ref_parts(change)[1] == "!"
                    else "Committer date, not landing date"
                )
                lines.append(f"  {date_meaning}: {change}")
    if len(lines) == 1:
        lines.append("No qualifying changes recorded.")
    return "\n".join(lines)


class Log:
    """A log's settings and records, as its files said when the command started."""

    def __init__(self, root):
        self.root = root
        self.bytes_at_start = self.current_bytes()
        fixlog_json_bytes, records_bytes = self.bytes_at_start
        self.fixlog_json = parse_fixlog_json(fixlog_json_bytes)
        if records_bytes is None:
            self.records = None
        else:
            self.records = json.loads(
                records_bytes, object_pairs_hook=object_without_duplicate_keys
            )
            need(isinstance(self.records, dict), "data/records.json must hold one JSON object.")
        self.config, self.workflow_record = settings_in_force(root, self.fixlog_json, self.records)

    def current_bytes(self):
        return bytes_or_none(self.root / FIXLOG_JSON), bytes_or_none(self.root / RECORDS)

    def need_unchanged_files(self):
        need(
            self.current_bytes() == self.bytes_at_start,
            "fixlog.json or the records changed during processing; retry.",
        )

    def saved_snapshot(self):
        """The records, once they are known to be valid and to belong to the settings."""
        need(self.records is not None, "No records yet; run fixlog sync first.")
        need_snapshot_for(self.config, self.records)
        return self.records

    def is_generated(self, path):
        """Whether Fixlog wrote the file. Its README and its pictures start with the mark."""
        if (self.root / path).is_symlink():
            return False
        content = bytes_or_none(self.root / path) or b""
        return content.startswith((f"{MARK}\n".encode(), f"{MARK_BEFORE_RENAME}\n".encode()))

    def need_generated(self, path):
        need(
            not os.path.lexists(self.root / path) or self.is_generated(path),
            f"Refusing to overwrite an existing, non-generated {path}.",
        )

    def picture_paths(self):
        """The files that have the name of a chart or of a card's picture. Some may be the user's own."""
        files_named_like_cards = [
            path.relative_to(self.root)
            for path in (self.root / "data").glob(CARD_FILE_PATTERN)
            if not path.is_dir()
        ]
        return [*CHART_FILES, *OLD_CHART_FILES, *files_named_like_cards]

    def generated_files(self, snapshot):
        """The content of the README and the pictures for a snapshot, or None for an old picture that has to go."""
        texts = {path: None for path in self.picture_paths() if self.is_generated(path)}
        colors = picture_colors(self.config)
        pictures = card_files(cards(self.config, snapshot), colors)
        for chart in charts(self.config, snapshot):
            pictures[picture_file(chart.name)] = chart.svg(colors)
        texts |= {path: f"{MARK}\n{svg}" for path, svg in pictures.items()}
        texts[README] = render(self.config, snapshot, self.fixlog_json is not None)
        return {
            path: None if text is None else text.encode("utf-8") for path, text in texts.items()
        }

    def save(self, snapshot):
        """Write the README and pictures of a snapshot, and the snapshot itself if it isn't the saved one."""
        generated_files = self.generated_files(snapshot)
        self.need_unchanged_files()
        for path in generated_files:
            self.need_generated(path)
        if snapshot is not self.records:
            replace_file(self.root / RECORDS, json_bytes(snapshot))
        for path, content in generated_files.items():
            if content is None:
                (self.root / path).unlink()
            else:
                replace_file(self.root / path, content)


def init(root, args):
    root.mkdir(parents=True, exist_ok=True)
    with writer_lock(root):
        need(
            not any((root / path).exists() for path in (FIXLOG_JSON, RECORDS, README)),
            "Initialize in an empty directory without an existing configuration, records or README.",
        )
        config = {
            "version": 1,
            "user": normalize_github_login(args.user),
            "repositories": [normalize_repository_name(name) for name in args.repo],
            "entries": [],
            "exclude": [],
        }
        if args.since:
            config["since"] = args.since
        replace_file(root / FIXLOG_JSON, json_bytes(validated_config(config)))
    print(
        "Created fixlog.json. Next: fixlog sync, then fixlog review."
        if config["repositories"]
        else 'Created fixlog.json. No repository is tracked yet: list each one in "repositories", '
        'such as "owner/name", or "owner/*" for all public ones, before fixlog sync.'
    )


def today(log, args):
    print(activity_on_date(log.config, log.saved_snapshot(), args.date or utc_today()))


def add(log, args):
    with writer_lock(log.root):
        snapshot = log.saved_snapshot() if args.test else None
        save_curation(log, config_after_add(log.config, args, snapshot))


def exclude(log, args):
    with writer_lock(log.root):
        save_curation(log, config_after_exclude(log.config, args))


def save_curation(log, config):
    log.need_unchanged_files()
    if config == log.config:
        print("No curation change.")
        return
    # A setting that only the workflow file holds stays out of fixlog.json.
    names_in_file = {"version", "entries", "exclude", *(log.fixlog_json or {})}
    replace_file(
        log.root / FIXLOG_JSON,
        json_bytes({name: value for name, value in config.items() if name in names_in_file}),
    )
    print("Updated fixlog.json. Run 'fixlog sync' to bring the log up to date.")


def review(log, args):
    snapshot = log.saved_snapshot()
    entries = list(visible_entries(log.config, snapshot))
    suggestions = review_suggestions(log.config, snapshot)
    for entry in entries:
        _, stale_paths = test_links_and_stale_paths(entry, snapshot)
        if stale_paths:
            print(
                f"Test links need review for {entry_subject(entry)}: {', '.join(stale_paths)}. "
                "The credited change no longer matches. Check its source before attaching tests again."
            )
    if suggestions:
        print(
            "Suggested public links (not confirmed, and a reference isn't counted). Fill in the empty title, "
            "and use --full instead of --reference once you've checked the fix:"
        )
        for suggestion in suggestions:
            print(
                shlex.join(
                    [
                        "fixlog",
                        "add",
                        suggestion["issue"],
                        "--title",
                        "",
                        "--reference",
                        suggestion["ref"],
                    ]
                )
            )
    issues_without_title = sorted(
        entry["issue"]
        for entry in entries
        if "issue" in entry and entry["title"] == neutral_title(entry["issue"])
    )
    if issues_without_title:
        print("Issues still using a placeholder title (fill in the empty title):")
        for issue in issues_without_title:
            print(shlex.join(["fixlog", "add", issue, "--title", ""]))
    if args.all:
        refs_in_entries = set().union(*map(entry_refs, entries))
        refs_without_entry = sorted(
            set(snapshot["candidates"]) - refs_in_entries - set(log.config["exclude"])
        )
        if suggestions:
            print()
        print("\n".join(refs_without_entry) if refs_without_entry else "No uncurated discoveries.")
    elif not suggestions and not issues_without_title:
        print("No suggested public links. Use 'fixlog review --all' to see uncurated IDs.")


def check(log, args):
    for path, content in log.generated_files(log.saved_snapshot()).items():
        need(
            bytes_or_none(log.root / path) == content,
            f"{path} differs from the current records; run fixlog build.",
        )
    print("README and records agree. This was an offline check.")


def build(log, args):
    with writer_lock(log.root):
        log.save(log.saved_snapshot())
    print("Built README from saved observations.")


def sync(log, args):
    with writer_lock(log.root):
        log.need_generated(README)
        snapshot = refreshed_snapshot(log, args.changes_only)
        log.save(snapshot)
    if snapshot is not log.records:
        print_newly_and_no_longer_counted(log.records, snapshot, args.changes_only)
    elif not args.changes_only:
        print("Checked GitHub; the saved observations did not change.")


def refreshed_snapshot(log, changes_only):
    """Ask GitHub, and return what the records have to hold now: log.records itself if nothing has to be saved."""
    if log.records is not None:
        validate_saved_records(log.records, before_sync=True)
        need(
            log.records["user"] == log.config["user"],
            "Profile user changed; initialize a separate history.",
        )
    snapshot = collect(GitHub(), log.config, log.records)
    snapshot["counted"] = sorted(
        entry_subject(entry)
        for entry in visible_entries(log.config, snapshot)
        if any(True for _ in credited_changes(entry, snapshot))
    )
    snapshot["checked"] = utc_today()
    if log.workflow_record:
        snapshot["workflow"] = log.workflow_record
    validate_snapshot(snapshot)
    return snapshot_to_save(log.records, snapshot, changes_only)


def snapshot_to_save(saved, snapshot, changes_only):
    """Decide what a sync saves: the new snapshot, only its settings and candidates, or nothing (the saved one itself).

    The first check of a calendar month is saved even if no fact is new. The setting "months" counts back from the
    saved check, so the README's months have to move on. And GitHub can switch off the schedule of a repository after
    60 days without activity, so a log without new fixes still gets something to commit each month.
    """
    if (
        saved is None
        or saved.get("checked", "")[:7] != snapshot["checked"][:7]
        or snapshot_facts_to_compare(saved, changes_only)
        != snapshot_facts_to_compare(snapshot, changes_only)
    ):
        return snapshot
    if saved.get("workflow") == snapshot.get("workflow"):
        return saved
    # The settings are new, such as the layout. Apart from them, only the candidates and the tips of the default
    # branches can differ here. The saved check stays the last one, so its day and its tips stay too.
    return {**snapshot, "checked": saved["checked"], "repos": saved["repos"]}


def print_newly_and_no_longer_counted(records, snapshot, changes_only):
    """Tell which entries are counted since the last sync, and which no longer are."""
    if not changes_only:
        print("Updated the public records and README.")
    if records is not None and "counted" not in records:
        print(
            "Recorded the starting list of counted records; earlier membership was not saved.",
            file=sys.stderr if changes_only else sys.stdout,
        )
        return
    counted_before = set(records["counted"]) if records is not None else set()
    counted_now = set(snapshot["counted"])
    for issue_or_change in sorted(counted_now - counted_before):
        print(f"Added: {github_url(issue_or_change)}")
    for issue_or_change in sorted(counted_before - counted_now):
        print(f"No longer counted: {github_url(issue_or_change)}")


COMMANDS = {
    "add": add,
    "exclude": exclude,
    "today": today,
    "review": review,
    "check": check,
    "build": build,
    "sync": sync,
}


def run(args):
    need(
        not any(
            (args.root / path).is_symlink()
            for path in (FIXLOG_JSON, RECORDS.parent, RECORDS, *CHART_FILES, README, LOCK)
        ),
        "fixlog.json, README.md, the data folder and Fixlog's files in it must not be symbolic links.",
    )
    if args.command == "init":
        init(args.root, args)
        return
    if args.command == "today":
        need(args.date is None or is_date(args.date), "Use YYYY-MM-DD for a valid UTC date.")
    COMMANDS[args.command](Log(args.root), args)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="fixlog", description="An evidence-linked history of public GitHub fixes."
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path("."),
        help="directory holding fixlog.json (default: current)",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    init_parser = commands.add_parser(
        "init", help="create a new configuration in an empty directory"
    )
    init_parser.add_argument("--user", required=True)
    init_parser.add_argument(
        "--repo",
        action="append",
        default=[],
        help="public owner/name, or owner/* for all public ones; repeatable",
    )
    init_parser.add_argument("--since", help="inclusive UTC date for discovering candidates")
    add_parser = commands.add_parser(
        "add", help="curate a public issue or change without asserting GitHub facts"
    )
    add_parser.add_argument("target", help="owner/repo#issue, !PR, @full-sha, or a GitHub link")
    add_parser.add_argument("--title", help="required for a new entry")
    add_parser.add_argument(
        "--description", help="editorial description, never replaced automatically"
    )
    add_parser.add_argument("--category", help="optional category")
    add_parser.add_argument(
        "--featured", action="store_true", default=None, help="mark the entry as featured"
    )
    add_parser.add_argument(
        "--test",
        action="append",
        default=[],
        metavar="PATH[#LSTART-LEND]",
        help="link a source at the saved fix revision; repeat for more paths",
    )
    for relation in RELATIONS:
        add_parser.add_argument(
            "--" + relation,
            action="append",
            default=[],
            metavar="CHANGE",
            help=f"add a {relation} relationship to a PR or commit, repeatable",
        )
    exclude_parser = commands.add_parser(
        "exclude", help="hide a public record or review candidate while retaining its curation"
    )
    exclude_parser.add_argument("target", help="owner/repo#issue, !PR, @full-sha, or a GitHub link")
    exclude_parser.add_argument("--undo", action="store_true", help="remove the explicit exclusion")
    today_parser = commands.add_parser(
        "today", help="show eligible changes recorded for a UTC date without syncing"
    )
    today_parser.add_argument(
        "--date", metavar="YYYY-MM-DD", help="select a UTC date (default: today)"
    )
    review_parser = commands.add_parser("review", help="show suggested links awaiting curation")
    review_parser.add_argument(
        "--all", action="store_true", help="also list all uncurated public IDs"
    )
    for name, description in [
        ("sync", "refresh GitHub facts and write the README"),
        ("build", "rebuild Markdown offline"),
        ("check", "validate records and generated README offline"),
    ]:
        command_parser = commands.add_parser(name, help=description)
        if name == "sync":
            command_parser.add_argument(
                "--changes-only", action="store_true", help="print only records added or removed"
            )
    try:
        run(parser.parse_args(argv))
        return 0
    except Problem as exc:
        print(f"fixlog: {exc}", file=sys.stderr)
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        # Never print raw response fields, credentials, filesystem paths or editor text.
        print(
            "fixlog: missing, unreadable or malformed input; check the configuration and GitHub response.",
            file=sys.stderr,
        )
    return 2
