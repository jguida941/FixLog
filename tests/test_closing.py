"""Discovery tests distinguish candidates from exact public GitHub closure evidence."""

from copy import deepcopy
import json
from pathlib import Path
import shlex
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from fixlog.closing import issues_after_closing_words
from fixlog.github import GitHub
from fixlog.model import Problem
from tests import test_cli as fixture
from tests.test_cli import API, DATE, REPO, SHA, pr


class TimelineAPI(API):
    def __init__(self):
        super().__init__()
        self.issues[4].update(
            title="A maintainer's report", state_reason="completed", labels=[{"name": "Bug"}]
        )
        self.issues[4]["user"] = {"login": "reporter", "id": 42}
        self.pulls[9]["body"] = "Fixes #4.\nDo-not-export prose."
        self.events = [self.event()]
        self.timeline_next = False
        self.commit_message = ""

    def event(self, key=88, sha=SHA, when=DATE, kind="closed"):
        return {
            "id": key,
            "event": kind,
            "created_at": when,
            "commit_id": sha,
            "commit_url": f"https://api.github.com/repos/{REPO}/commits/{sha}" if sha else None,
            "actor": {"login": "maintainer", "id": 128},
        }

    def get(self, path):
        query = urlsplit(path)
        args = parse_qs(query.query)
        if query.path == f"/repos/{REPO}/issues/4/timeline":
            self.calls.append(path)
            if int(args["page"][0]) == 1:
                return deepcopy(self.events), self.timeline_next
            raise Problem("Timeline was interrupted.")
        body, next_page = super().get(path)
        if query.path == "/search/commits":
            for x in body["items"]:
                x["commit"] = {"message": self.commit_message}
        return body, next_page


class Closure(unittest.TestCase):
    save = fixture.Run.save
    cli = fixture.Run.cli
    outputs = fixture.Run.outputs

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.api = TimelineAPI()
        self.entry = {
            "issue": REPO + "#4",
            "title": "Manual title",
            "implementations": [{"ref": REPO + "!9", "relation": "full"}],
        }
        self.config = {
            "version": 1,
            "user": "octo",
            "repositories": [REPO],
            "entries": [],
            "exclude": [],
        }
        self.save()
        patched = patch("fixlog.cli.GitHub", return_value=self.api)
        patched.start()
        self.addCleanup(patched.stop)

    def test_exact_closure_of_another_reporter_bug_is_attributed_without_curation(self):
        self.cli("sync")
        state, doc = self.outputs()
        observed = json.loads(state)
        self.assertEqual(
            observed["auto"][REPO + "#4"],
            {"ref": REPO + "!9", "revision": SHA, "event_id": 88, "bug_label": "bug"},
        )
        self.assertFalse(observed["items"][REPO + "#4"]["own"])
        self.assertIn(b"GitHub closing event", doc)
        self.assertIn(b"GitHub closed the issue with this change", doc)
        self.assertNotIn(b"Verification attested", doc)
        self.assertNotIn(b"full relationship", doc)
        self.assertNotIn(b"Do-not-export", state + doc)
        self.assertNotIn(b"A maintainer", state + doc)
        review = self.cli("review")
        self.assertIn("placeholder title", review)
        self.assertNotIn("--reference", review)
        self.cli("check")
        self.cli("sync")
        self.assertEqual((state, doc), self.outputs())
        self.assertIn(REPO + "!9", self.cli("today", "--date", DATE[:10]))

    def test_attach_to_automatic_fix_without_manually_linking_it(self):
        self.cli("sync")
        before, _ = self.outputs()
        issue = REPO + "#4"
        paths = ("tests/test_match.py#L7-L11", "tests/test_other.py")
        self.cli("add", issue, "--test", paths[0], "--test", paths[1])
        self.cli("add", issue, "--test", paths[1])
        self.cli("build")
        cfg = json.loads((self.root / "fixlog.json").read_text())["entries"][0]
        self.assertEqual((cfg["implementations"], cfg["tests"]), ([], list(paths)))
        current, doc = self.outputs()
        self.assertEqual(current, before)
        for chosen in paths:
            self.assertIn(f"https://github.com/{REPO}/blob/{SHA}/{chosen}".encode(), doc)
        self.assertIn(b"GitHub closing event", doc)
        self.assertNotIn(b"Verification attested by", doc)

        # A new observed revision of the same PR may not inherit either linked path.
        new = "d" * 40
        snapshot = self.root / "data" / "records.json"
        earlier = json.loads(current)
        earlier["auto"][issue]["revision"] = earlier["items"][REPO + "!9"]["sha"] = new
        snapshot.write_text(json.dumps(earlier))
        self.cli("build")
        for rev in (new, SHA):
            self.assertNotIn(f"/blob/{rev}/tests/".encode(), self.outputs()[1])
        self.assertIn(paths[0], self.cli("review"))
        self.cli("add", issue, "--test", paths[0])
        self.cli("build")
        self.assertIn(f"/blob/{new}/{paths[0]}".encode(), self.outputs()[1])
        self.assertNotIn(paths[1].encode(), self.outputs()[1])

    def test_title_review_includes_automatic_and_test_only_then_clears(self):
        self.cli("sync")
        key = REPO + "#4"
        for has_test in (False, True):
            if has_test:
                self.cli("add", key, "--test", "tests/a.py")
            cmd = next(
                shlex.split(line)
                for line in self.cli("review").splitlines()
                if line.startswith("fixlog add ")
            )
            self.assertEqual(cmd, ["fixlog", "add", key, "--title", ""])
            self.cli(*cmd[1:], rc=2)
        cmd[-1] = "Reviewed wording"
        self.cli(*cmd[1:])
        self.cli("build")
        self.assertNotIn("placeholder title", self.cli("review"))
        self.assertIn(b"GitHub closing event", self.outputs()[1])
        self.assertIn(b"tests/a.py", self.outputs()[1])

    def test_ordinary_file_names_with_brackets_spaces_or_signs_can_be_linked(self):
        self.cli("sync")
        for path, link in (
            ("app/[id]/page.test.tsx#L3-L9", "app/%5Bid%5D/page.test.tsx#L3-L9"),
            ("tests/my test (1).py", "tests/my%20test%20%281%29.py"),
            ("src/@types/a+b.test.ts", "src/%40types/a%2Bb.test.ts"),
            ("tests/prüfung.py", "tests/pr%C3%BCfung.py"),
        ):
            with self.subTest(path=path):
                self.cli("add", REPO + "#4", "--test", path)
                self.cli("build")
                self.assertIn(
                    f"](https://github.com/{REPO}/blob/{SHA}/{link})".encode(), self.outputs()[1]
                )
                self.cli("check")

    def test_a_test_goes_to_the_named_change_when_two_are_credited(self):
        self.api.pulls[11] = pr(11)
        key, link = REPO + "#4", f"](https://github.com/{REPO}/blob/{SHA}/"
        self.cli(
            "add",
            key,
            "--title",
            "Fixed in two parts",
            "--full",
            REPO + "!9",
            "--full",
            REPO + "!11",
        )
        self.cli("sync")
        config = self.root / "fixlog.json"
        before = config.read_bytes()
        self.assertIn(
            "--full owner/repo!7 --test PATH", self.cli("add", key, "--test", "tests/a.py", rc=2)
        )
        self.assertEqual(config.read_bytes(), before)
        self.cli("add", key, "--full", REPO + "!11", "--test", "tests/a.py")
        self.cli("add", key, "--full", REPO + "!11", "--test", "tests/b.py")
        entry = json.loads(config.read_bytes())["entries"][0]
        self.assertEqual(
            (entry["tests"], entry["test_source"]["change"]),
            (["tests/a.py", "tests/b.py"], REPO + "!11"),
        )
        self.cli("build")
        self.assertEqual(self.outputs()[1].decode().count(link), 4)
        # A test for the other change must not quietly replace the ones that are linked and current.
        before = config.read_bytes()
        self.assertIn(
            f"already links tests for {REPO}!11",
            self.cli("add", key, "--full", REPO + "!9", "--test", "tests/c.py", rc=2),
        )
        self.assertEqual(config.read_bytes(), before)

    def test_a_test_never_goes_to_another_change_than_the_named_one(self):
        self.api.pulls[11] = {
            **pr(11),
            "state": "open",
            "merged": False,
            "merged_at": None,
            "closed_at": None,
        }
        key, counted, waiting = REPO + "#4", REPO + "!9", REPO + "!11"
        self.cli("add", key, "--title", "A title", "--full", counted, "--full", waiting)
        self.cli("sync")
        config = self.root / "fixlog.json"
        before = config.read_bytes()
        for named in (
            ("--full", waiting),
            ("--partial", waiting),
            ("--full", counted, "--full", waiting),
        ):
            with self.subTest(named=named):
                message = self.cli("add", key, *named, "--test", "tests/a.py", rc=2)
                self.assertIn("Name the one credited change this test belongs to", message)
                self.assertEqual(config.read_bytes(), before)
        for named in (
            (),
            ("--full", counted),
            ("--full", counted, "--partial", waiting),
            ("--reference", waiting),
        ):
            with self.subTest(named=named):
                config.write_bytes(before)
                self.cli("add", key, *named, "--test", "tests/a.py")
                entry = json.loads(config.read_bytes())["entries"][0]
                self.assertEqual(entry["test_source"], {"change": counted, "revision": SHA})

    def test_bad_test_sources_leave_all_three_files_alone(self):
        self.cli("sync")
        config = self.root / "fixlog.json"
        before = (config.read_bytes(), self.outputs())
        for bad in (
            "../escape.py",
            "/outside.py",
            "https://host/path",
            "ok.py#L20-L10",
            "x.py#L0",
            "x.py#L1-L1000001",
            "a/../b.py",
            "a//b.py",
            "a/",
            "a\\b.py",
            "a%2fb.py",
            "a.py?raw=1",
            "a\nb.py",
            " a.py",
        ):
            with self.subTest(path=bad):
                self.cli("add", REPO + "#4", "--test", bad, rc=2)
                self.assertEqual((config.read_bytes(), self.outputs()), before)
        self.cli("add", REPO + "#6", "--test", "tests/t.py", rc=2)
        self.assertEqual((config.read_bytes(), self.outputs()), before)

    def test_sync_reports_membership_even_if_curation_changed_between_refreshes(self):
        u = f"https://github.com/{REPO}/issues/4"
        self.assertIn("Added: " + u, self.cli("sync"))
        self.assertNotIn("Added:", self.cli("sync"))
        self.cli("add", REPO + "#4", "--title", "Editorial change only")
        self.assertEqual(self.cli("sync", "--changes-only"), "")
        self.api.issues[4].update(state="open", closed_at=None)
        self.assertEqual(
            self.cli("sync", "--changes-only").splitlines(), ["No longer counted: " + u]
        )
        self.assertNotIn("No longer counted:", self.cli("sync"))
        self.api.issues[4].update(state="closed", closed_at=DATE)
        self.assertIn("Added: " + u, self.cli("sync"))
        self.cli("exclude", REPO + "!9")
        self.cli("build")
        self.assertNotIn(b"/pull/9", self.outputs()[1])
        self.cli("exclude", REPO + "!9", "--undo")
        self.api.issues[4].update(state="open", closed_at=None)
        self.cli("sync")
        # A manually attributed fix remains credited even when its issue is open.
        self.cli("add", REPO + "#4", "--title", "My checked title", "--full", REPO + "!9")
        self.assertIn("Added: " + u, self.cli("sync"))
        self.cli("exclude", REPO + "#4")
        self.assertIn("No longer counted: " + u, self.cli("sync"))

    def test_an_unrelated_new_issue_gives_the_daily_refresh_nothing_to_commit(self):
        with patch("fixlog.cli.utc_today", return_value="2026-02-02"):
            self.cli("sync", "--changes-only")
        before = self.outputs()
        self.api.issues[7] = fixture.issue(7, state="open")
        with patch("fixlog.cli.utc_today", return_value="2026-02-03"):
            self.assertEqual(self.cli("sync", "--changes-only"), "")
            self.assertEqual(self.outputs(), before)
        # The list is saved with the first check of a month, with a real change, and by a sync at the keyboard.
        with patch("fixlog.cli.utc_today", return_value="2026-03-01"):
            self.cli("sync", "--changes-only")
        self.assertIn(REPO + "#7", json.loads(self.outputs()[0])["candidates"])
        self.api.issues[8] = fixture.issue(8, state="open")
        self.api.issues[4].update(state="open", state_reason="reopened", closed_at=None)
        with patch("fixlog.cli.utc_today", return_value="2026-03-02"):
            self.cli("sync", "--changes-only")
        self.assertIn(REPO + "#8", json.loads(self.outputs()[0])["candidates"])
        self.api.issues[9] = fixture.issue(9, state="open")
        with patch("fixlog.cli.utc_today", return_value="2026-03-03"):
            self.cli("sync")
        self.assertIn(REPO + "#9", json.loads(self.outputs()[0])["candidates"])

    def test_the_first_default_tip_of_a_project_is_saved_by_itself(self):
        self.api.issues[4].update(state="open", state_reason=None, closed_at=None)
        with patch("fixlog.cli.utc_today", return_value="2026-02-02"):
            self.cli("sync", "--changes-only")
        first = json.loads(self.outputs()[0])
        self.assertNotIn("default_tip", first["repos"][REPO])
        # Someone else's commit closes the issue, so fixlog looks at the change that names it, and credits nothing.
        self.api.issues[4].update(state="closed", state_reason="completed", closed_at=DATE)
        self.api.events = [self.api.event(sha="c" * 40)]
        with patch("fixlog.cli.utc_today", return_value="2026-02-03"):
            self.cli("sync", "--changes-only")
        second = json.loads(self.outputs()[0])
        self.assertEqual(second["repos"][REPO].pop("default_tip"), self.api.tip)
        self.assertEqual(
            (first.pop("checked"), second.pop("checked")), ("2026-02-02", "2026-02-03")
        )
        self.assertEqual(first, second)

    def test_old_snapshot_establishes_membership_once_without_fabricating_a_delta(self):
        self.cli("sync")
        path = self.root / "data" / "records.json"
        state = json.loads(path.read_bytes())
        del state["counted"]
        path.write_text(json.dumps(state))
        result = self.cli("sync")
        self.assertIn("earlier membership was not saved", result)
        self.assertNotIn("Added:", result)
        self.assertNotIn("starting list", self.cli("sync"))

    def test_an_old_snapshot_without_account_ids_does_not_pass_on_its_candidates(self):
        self.cli("sync")
        records_path = self.root / "data" / "records.json"
        records = json.loads(records_path.read_bytes())
        del records["user_id"]
        for facts in records["items"].values():
            del facts["author_id"]
        records["candidates"].append(REPO + "#77")
        records_path.write_text(json.dumps(records))
        self.cli("sync")
        self.assertNotIn(REPO + "#77", self.cli("review", "--all"))

    def test_a_restoring_sync_keeps_a_fix_that_a_new_search_no_longer_finds(self):
        # Its text no longer names the issue, so only the saved credit leads the sync back to it.
        self.cli("sync")
        self.api.pulls[9]["body"] = "The closing words are gone."
        records_path = self.root / "data" / "records.json"
        records = json.loads(records_path.read_bytes())
        del records["repos"][REPO]["default_tip"]
        records_path.write_text(json.dumps(records))
        self.cli("sync")
        self.assertEqual(json.loads(self.outputs()[0])["auto"][REPO + "#4"]["ref"], REPO + "!9")

    def test_null_close_event_creates_copyable_neutral_suggestion(self):
        self.api.events = [self.api.event(sha=None)]
        self.cli("sync")
        state, doc = self.outputs()
        self.assertNotIn("auto", json.loads(state))
        self.assertNotIn(b"**Merged**", doc)
        review = self.cli("review")
        shell = next(line for line in review.splitlines() if line.startswith("fixlog add "))
        arguments = shlex.split(shell)
        self.assertEqual(
            arguments, ["fixlog", "add", REPO + "#4", "--title", "", "--reference", REPO + "!9"]
        )
        config_path = self.root / "fixlog.json"
        original = config_path.read_bytes()
        self.cli(*arguments[1:], rc=2)
        self.assertEqual(config_path.read_bytes(), original)
        self.assertEqual((state, doc), self.outputs())
        self.cli("add", REPO + "#4", "--title", "My title for the unconfirmed issue")
        self.cli("sync")
        self.assertIn("Suggested public links", self.cli("review"))
        arguments[4] = "My title for the unconfirmed issue"
        self.cli(*arguments[1:])
        self.cli("sync")
        self.assertNotIn(b"**Merged**", self.outputs()[1])
        self.assertNotIn("Suggested public links", self.cli("review"))

    def test_a_suggestion_stays_until_that_change_or_a_fix_is_linked(self):
        self.api.events = [self.api.event(sha=None)]
        self.api.pulls[10] = dict(pr(10), body=self.api.pulls[9]["body"])
        self.api.pulls[11] = pr(11)
        self.cli("sync")
        key, first, second = REPO + "#4", REPO + "!9", REPO + "!10"
        config, records = self.root / "fixlog.json", self.root / "data" / "records.json"
        without_entries, suggested_both = config.read_bytes(), records.read_bytes()
        add = ("add", key, "--title", "A title")
        add_other_issue = ("add", REPO + "#5", "--title", "Another title")
        for commands, expected in (
            ((), [first, second]),
            ((add,), [first, second]),
            (((*add, "--reference", second),), [first]),
            (((*add, "--reference", REPO + "!11"),), [first, second]),
            (((*add, "--reference", first, "--reference", second),), []),
            (((*add, "--full", second),), []),
            (((*add, "--partial", second),), []),
            (((*add, "--reference", second), ("exclude", first)), []),
            (((*add, "--reference", second), ("exclude", key)), []),
            (((*add_other_issue, "--reference", second),), [first, second]),
        ):
            config.write_bytes(without_entries)
            records.write_bytes(suggested_both)
            for command in commands:
                self.cli(*command)
            for after_a_sync in (False, True):
                with self.subTest(commands=commands, after_a_sync=after_a_sync):
                    if after_a_sync:
                        self.cli("sync")
                    suggested = [
                        shlex.split(line)[-1]
                        for line in self.cli("review").splitlines()
                        if "--reference" in shlex.split(line)
                    ]
                    self.assertCountEqual(suggested, expected)

    def test_the_order_of_search_results_changes_no_file(self):
        self.api.events = [self.api.event(sha=None)]
        self.api.pulls[10] = dict(pr(10), body=self.api.pulls[9]["body"])
        self.cli("sync")
        before = self.outputs()
        self.assertEqual(len(json.loads(before[0])["suggestions"]), 2)
        self.api.pulls = dict(reversed(self.api.pulls.items()))
        self.cli("sync")
        self.assertEqual(self.outputs(), before)

    def test_review_puts_suggestions_first_and_requires_all_for_bare_ids(self):
        self.api.events = [self.api.event(sha=None)]
        self.cli("sync")
        self.api.calls.clear()
        before = self.outputs()
        brief = self.cli("review").splitlines()
        expanded = self.cli("review", "--all").splitlines()
        self.assertEqual(len(brief), 2)
        self.assertTrue(brief[0].startswith("Suggested public links (not confirmed"))
        self.assertTrue(brief[1].startswith("fixlog add "))
        self.assertEqual(brief, expanded[:2])
        self.assertNotIn(f"{REPO}#5", brief)
        self.assertIn(f"{REPO}#5", expanded[3:])
        self.assertEqual(self.api.calls, [])
        self.assertEqual(before, self.outputs())
        self.api.events = [self.api.event()]
        self.cli("sync")
        self.assertIn("placeholder title", self.cli("review"))
        self.assertIn(f"{REPO}#5", self.cli("review", "--all").splitlines())
        self.assertNotIn(f"{REPO}#4", self.cli("review", "--all").splitlines())

    def test_title_only_entry_preserves_bound_closure_in_build_and_sync(self):
        self.cli("sync")
        initial, _ = self.outputs()
        accepted = json.loads(initial)["auto"][REPO + "#4"]
        self.cli(
            "add",
            REPO + "#4",
            "--title",
            "A chosen title",
            "--description",
            "Keep the exact closing event.",
        )
        for verb in ("build", "sync"):
            with self.subTest(verb=verb):
                self.cli(verb)
                self.cli("check")
                state, doc = self.outputs()
                self.assertEqual(initial, state)
                self.assertEqual(accepted, json.loads(state)["auto"][REPO + "#4"])
                self.assertIn(b"A chosen title", doc)
                self.assertIn(b"Keep the exact closing event.", doc)
                self.assertIn(b"GitHub closed the issue with this change", doc)
                self.assertIn(f"/issues/4#event-{accepted['event_id']}".encode(), doc)
        self.cli("add", REPO + "#4", "--reference", REPO + "!9")
        self.cli("sync")
        state, doc = self.outputs()
        self.assertNotIn("auto", json.loads(state))
        self.assertIn(b"A chosen title", doc)
        self.assertNotIn(b"GitHub closed the issue with this change", doc)

    def test_a_reference_adds_evidence_and_never_removes_the_count(self):
        self.api.pulls[11] = pr(11)
        self.cli("sync")
        issue = REPO + "#4"
        self.cli("add", issue, "--title", "Real bug", "--reference", REPO + "!11")
        self.cli("sync")
        self.cli("add", issue, "--test", "tests/a.py")
        for command in ("build", "sync"):
            self.cli(command)
            state, doc = self.outputs()
            self.assertEqual(json.loads(state)["counted"], [issue])
            self.assertEqual(json.loads(state)["auto"][issue]["ref"], REPO + "!9")
            self.assertIn(b"GitHub closed the issue with this change", doc)
            self.assertIn(b"listed by hand as a reference, not a fix", doc)
            self.assertIn(f"/blob/{SHA}/tests/a.py".encode(), doc)
        # The user's word on the counted change itself still wins.
        self.cli("add", issue, "--reference", REPO + "!9")
        for command in ("build", "sync"):
            self.cli(command)
            self.assertNotIn(b"GitHub closed the issue with this change", self.outputs()[1])
        self.assertEqual(json.loads(self.outputs()[0])["counted"], [])

    def test_review_says_that_a_reference_is_not_counted(self):
        self.api.events = [self.api.event(sha=None)]
        self.cli("sync")
        self.assertIn("use --full", self.cli("review").splitlines()[0])

    def test_ineligible_or_ambiguous_closed_issues_stay_out_of_automatic_counts(self):
        original_issue = deepcopy(self.api.issues[4])
        original_events = deepcopy(self.api.events)
        cases = (
            ({"labels": [{"name": "enhancement"}]}, original_events),
            ({"state_reason": "not_planned"}, original_events),
            ({"state": "open", "state_reason": "reopened", "closed_at": None}, original_events),
            ({"closed_at": "2026-01-01T18:00:00Z"}, original_events),
            ({}, [self.api.event(sha="a" * 39 + "b")]),
            (
                {},
                [
                    dict(
                        self.api.event(),
                        commit_url="https://api.github.com/repos/wrong/repo/commits/" + SHA,
                    )
                ],
            ),
            ({}, [self.api.event(), self.api.event(89, sha=None, kind="reopened")]),
            ({}, [self.api.event(87, sha=None, kind="reopened"), self.api.event()]),
            (
                {"closed_at": "2026-01-01T18:00:00Z"},
                [self.api.event(), self.api.event(89, None, "2026-01-01T18:00:00Z")],
            ),
        )
        for fields, events in cases:
            with self.subTest(fields=fields, events=events):
                self.api.issues[4] = dict(original_issue, **fields)
                self.api.events = events
                self.cli("sync")
                self.assertNotIn("auto", json.loads(self.outputs()[0]))
                self.assertIn("Suggested public links", self.cli("review"))

    def test_the_two_closing_times_may_be_seconds_but_not_minutes_apart(self):
        for when, counted in (
            ("2026-01-01T12:00:01Z", 1),
            ("2026-01-01T11:59:59Z", 1),
            ("2026-01-01T12:00:05Z", 1),
            ("2026-01-01T12:00:06Z", 0),
            ("2026-01-01T12:05:00Z", 0),
        ):
            with self.subTest(when=when):
                self.api.events = [self.api.event(when=when)]
                self.cli("sync")
                self.assertEqual(len(json.loads(self.outputs()[0])["counted"]), counted)
        # A close, a reopening and another close within the allowance: only the last one can count.
        self.api.events = [
            self.api.event(),
            self.api.event(89, None, "2026-01-01T12:00:01Z", "reopened"),
            self.api.event(90, None, "2026-01-01T12:00:02Z"),
        ]
        self.cli("sync")
        self.assertEqual(json.loads(self.outputs()[0])["counted"], [])

    def test_other_author_does_not_inherit_credit_from_closing_actor(self):
        prefetch = dict(self.api.pulls[9], pull_request={})
        self.api.responses["!", 1] = (
            {"items": [prefetch], "total_count": 1, "incomplete_results": False},
            False,
        )
        self.api.pulls[9]["user"] = {"login": "octo", "id": 404}
        self.api.events = [dict(self.api.event(), actor={"login": "octo", "id": 7})]
        self.cli("sync")
        self.assertNotIn("auto", json.loads(self.outputs()[0]))
        self.assertIn("Suggested public links", self.cli("review"))

    def test_direct_commit_can_be_selected_and_defaults_never_enroll_other_repos(self):
        self.api.pulls[9]["body"] = "Fixes different/project#4\nRefs #4."
        self.api.commit_message = "Correct the sort\n\nFixes #4"
        self.cli("sync")
        self.assertEqual(
            json.loads(self.outputs()[0])["auto"][REPO + "#4"]["ref"], REPO + "@" + SHA
        )
        self.assertIn(b"**On default branch**", self.outputs()[1])
        self.assertFalse(any("different/project" in path for path in self.api.calls))

    def test_manual_override_fork_update_and_interruption_do_not_mint_credit(self):
        self.cli("sync")
        before = self.outputs()
        self.api.timeline_next = True
        self.cli("sync", rc=2)
        self.assertEqual(before, self.outputs())
        self.api.timeline_next = False
        self.config["entries"] = [
            dict(self.entry, implementations=[{"ref": REPO + "!9", "relation": "partial"}])
        ]
        self.save()
        self.cli("sync")
        self.assertNotIn("auto", json.loads(self.outputs()[0]))
        self.assertIn(b"**Partial contribution**", self.outputs()[1])
        self.config["entries"] = []
        self.api.repo["fork"] = True
        self.save()
        self.cli("sync")
        self.assertNotIn("auto", json.loads(self.outputs()[0]))

    def test_existing_event_survives_body_edits_but_not_a_reopen(self):
        self.cli("sync")
        previous = self.outputs()
        for body in ("Edited the wording without changing the issue history.", "Refs #4"):
            self.api.pulls[9]["body"] = body
            self.api.calls.clear()
            self.cli("sync")
            self.assertEqual(previous, self.outputs())
            self.assertTrue(any("/issues/4/timeline?" in path for path in self.api.calls))
        self.api.issues[4].update(state="open", state_reason="reopened", closed_at=None)
        self.api.events.append(self.api.event(89, None, "2026-01-01T18:00:00Z", "reopened"))
        self.cli("sync")
        self.assertNotIn("auto", json.loads(self.outputs()[0]))
        self.assertNotIn(b"**Merged**", self.outputs()[1])

    def test_a_history_in_several_pages_counts_only_if_every_page_that_github_promised_has_come(
        self,
    ):
        self.cli("sync")
        before = self.outputs()
        read = self.api.get
        label_events = [{"event": "labeled", "id": 1000 + number} for number in range(100)]

        def sync_with(*pages, rc):
            def get(path):
                if "/issues/4/timeline?" not in path:
                    return read(path)
                page = int(path.rsplit("page=", 1)[1])
                return deepcopy(pages[page - 1]), page < len(pages)

            with patch.object(self.api, "get", get):
                output = self.cli("sync", rc=rc)
            self.assertEqual(self.outputs(), before)
            return output

        sync_with(self.api.events, rc=0)
        sync_with(label_events, self.api.events, rc=0)
        sync_with(self.api.events, label_events, label_events[:3], rc=0)
        for pages in (
            (label_events, []),
            (self.api.events, []),
            (label_events, [], self.api.events),
            ([], self.api.events),
            (label_events, {}),
            (label_events, None),
            (label_events, [*label_events, *self.api.events]),
            ([label_events] * 11),
        ):
            with self.subTest([page and len(page) for page in pages]):
                self.assertIn("timeline", sync_with(*pages, rc=2))

    def fail_read(self, path, code):
        api = self.api.get
        transport = GitHub()
        failure = HTTPError("https://api.github.com" + path, code, "service response", {}, None)

        def get(request, **kwargs):
            if request != path:
                return api(request, **kwargs)
            with patch.object(transport._client, "open", side_effect=failure) as read:
                try:
                    return transport.get(request, **kwargs)
                finally:
                    self.assertEqual(read.call_count, 1)

        return patch.object(self.api, "get", side_effect=get)

    def test_unavailable_hint_is_not_an_authoritative_read_failure(self):
        for code in (301, 404, 410):
            with self.subTest(code=code), self.fail_read(f"/repos/{REPO}/issues/4", code):
                self.cli("sync")
                self.cli("check")
                self.assertNotIn("auto", json.loads(self.outputs()[0]))
                self.assertNotIn("Suggested public links", self.cli("review"))
        before = self.outputs()
        with self.fail_read(f"/repos/{REPO}/issues/4", 403):
            self.assertIn(f"HTTP 403 for {REPO}/issues/4", self.cli("sync", rc=2))
        self.assertEqual(before, self.outputs())

    def test_unavailable_known_issue_or_change_or_forbidden_read_preserves_the_snapshot(self):
        for curated in (False, True):
            self.config["entries"] = [self.entry] if curated else []
            self.save()
            self.cli("sync")
            before = self.outputs()
            for artifact in ("issues/4", "pulls/9"):
                for code in (301, 404, 410, 403):
                    with (
                        self.subTest(artifact=artifact, code=code, curated=curated),
                        self.fail_read(f"/repos/{REPO}/{artifact}", code),
                    ):
                        error = self.cli("sync", rc=2)
                        self.assertIn(f"HTTP {code}", error)
                        self.assertIn(f"{REPO}/{artifact}", error)
                        self.assertEqual(before, self.outputs())

    def test_inline_hint_does_not_grant_credit_without_an_exact_close(self):
        self.api.pulls[9]["body"] = "Fix overflow (fixes #4)"
        self.api.events = [self.api.event(sha=None)]
        self.cli("sync")
        state = json.loads(self.outputs()[0])
        self.assertNotIn("auto", state)
        self.assertIn({"issue": REPO + "#4", "ref": REPO + "!9"}, state["suggestions"])
        self.api.events = [self.api.event()]
        self.cli("sync")
        self.assertEqual(json.loads(self.outputs()[0])["auto"][REPO + "#4"]["event_id"], 88)

    def test_a_pull_request_that_also_lists_the_issue_as_a_reference_is_credited(self):
        for body in ("Refs #4.\n\nFixes #4.", "Fixes #4.\n\nRefs #4."):
            with self.subTest(body=body):
                self.api.pulls[9]["body"] = body
                (self.root / "data" / "records.json").unlink(missing_ok=True)
                self.cli("sync")
                self.assertEqual(
                    json.loads(self.outputs()[0])["auto"][REPO + "#4"]["ref"], REPO + "!9"
                )

    def test_hint_parser_matches_inline_and_multiple_targets_but_not_partial_or_other_repos(self):
        for text, numbers in (
            ("Fix overflow (fixes #4)", [4]),
            ("fix: overflow, closes #4", [4]),
            ("This fixes #4", [4]),
            ("Fixes #4, fixes #5", [4, 5]),
            ("Fixes #4.\nCloses https://github.com/" + REPO + "/issues/5", [4, 5]),
            ("Partially fixes #4.\nRefs #5.\nFixes outsider/project#6", []),
            ("The first pass partly closes #4, but resolves #5.", [5]),
            ("Fixes #4abc or Fixes #5/another-path.", []),
            (
                "Fixes http\u017f://github.com/" + REPO + "/issues/4",
                [],
            ),  # A letter that ignores case like an s.
        ):
            with self.subTest(text=text):
                self.assertEqual(
                    issues_after_closing_words(REPO, text), {f"{REPO}#{n}" for n in numbers}
                )
        self.assertEqual(
            issues_after_closing_words(
                "octo/issues", "Fixes https://github.com/Octo/Issues/issues/3"
            ),
            {"octo/issues#3"},
        )
