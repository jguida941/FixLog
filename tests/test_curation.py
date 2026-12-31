"""Ordinary command-line editing and discovery tests using a synthetic public source."""

from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from html import unescape
import io
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
import tempfile
import unittest
from unittest.mock import patch

from fixlog.cli import main
from tests.test_cli import API, BASE, REPO, SHA, pr


class CuratedLog(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.root = Path(sandbox.name)
        self.api = API()
        self.env = patch("fixlog.cli.GitHub", return_value=self.api)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.cfg = self.root / "fixlog.json"
        self.snapshot = self.root / "data" / "records.json"
        self.readme = self.root / "README.md"
        self.cmd("init", "--user", "octo", "--repo", REPO, "--since", "2026-01-01")

    def cmd(self, *args, rc=0):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            result = main(["--root", str(self.root), *args])
        self.assertEqual(result, rc, stderr.getvalue())
        return stdout.getvalue() if rc == 0 else stderr.getvalue()

    def files(self):
        return tuple(p.read_bytes() for p in (self.cfg, self.snapshot, self.readme))

    def test_add_mutates_only_curation_and_keeps_existing_prose(self):
        self.cmd("sync")
        before = self.files()
        self.cmd(
            "add",
            BASE + "/issues/4",
            "--title",
            "Original title",
            "--description",
            "Editorial note.",
            "--full",
            BASE + "/pull/9",
            "--featured",
        )
        self.assertEqual(self.files()[1:], before[1:])
        self.cmd("sync")
        self.assertIn(b"**Merged**", self.readme.read_bytes())
        self.cmd("add", REPO + "#4", "--reference", REPO + "!10")
        self.cmd("sync")
        records = json.loads(self.cfg.read_bytes())["entries"]
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["description"], "Editorial note.")
        self.assertEqual(
            [i["relation"] for i in records[0]["implementations"]], ["reference", "full"]
        )
        self.assertIn(b"Editorial note.", self.readme.read_bytes())
        self.assertIn(b"not credited", self.readme.read_bytes())
        before = self.files()
        self.cmd("add", REPO + "#4", "--reference", BASE + "/pull/10")
        self.assertEqual(before, self.files())

    def test_curated_prose_keeps_apostrophe_and_literal_markup(self):
        prose = "It's A&B; *not emphasis* <b>tag</b>."
        self.cmd("add", REPO + "#4", "--title", "Editorial entry", "--description", prose)
        self.cmd("sync")
        rendered = next(line for line in self.readme.read_text().splitlines() if "A&amp;B" in line)
        self.assertIn(r"\*not emphasis\*", rendered)
        self.assertIn("&lt;b&gt;tag&lt;/b&gt;", rendered)
        self.assertEqual(unescape(rendered).replace(r"\*", "*"), prose)

    def test_a_backslash_in_a_title_cannot_end_its_table_cell(self):
        self.cmd("add", REPO + "#4", "--title", r"Pipe C:\|x", "--full", REPO + "!9")
        self.cmd("sync")
        self.assertIn(r"[Pipe C:\\\|x](", self.readme.read_text())

    def test_conflicting_and_out_of_scope_edits_leave_all_bytes(self):
        self.cmd("add", REPO + "#4", "--title", "Keep this", "--full", REPO + "!9")
        self.cmd("sync")
        before = self.files()
        for args in (
            ("add", REPO + "#4", "--partial", REPO + "!9", "--full", BASE + "/pull/9"),
            ("add", REPO + "#4", "--title", "", "--full", REPO + "!10"),
            ("add", REPO + "#4", "--full", "another/repo!6"),
            ("add", REPO + "#4", "--full", "https://github.com.example.com/" + REPO + "/pull/9"),
            ("exclude", REPO + "!9"),
        ):
            with self.subTest(args=args):
                self.cmd(*args, rc=2)
                self.assertEqual(before, self.files())

    def test_explicit_replacements_keep_omitted_fields_and_other_links(self):
        self.cmd(
            "add",
            REPO + "#4",
            "--title",
            "Old title",
            "--reference",
            REPO + "!9",
            "--reference",
            REPO + "!10",
            "--description",
            "Keep this note.",
            "--category",
            "Timing",
            "--featured",
        )
        self.cmd("sync")
        self.assertNotIn(b"**Merged**", self.readme.read_bytes())
        previous = self.files()
        self.cmd("add", REPO + "#4", "--title", "Reviewed title", "--full", BASE + "/pull/9")
        self.assertEqual(self.files()[1:], previous[1:])
        self.cmd("build")
        self.cmd("check")
        entry = json.loads(self.cfg.read_bytes())["entries"][0]
        self.assertEqual(entry["title"], "Reviewed title")
        self.assertEqual(
            [entry["description"], entry["category"], entry["featured"]],
            ["Keep this note.", "Timing", True],
        )
        self.assertEqual(
            {i["ref"]: i["relation"] for i in entry["implementations"]},
            {REPO + "!9": "full", REPO + "!10": "reference"},
        )
        self.assertIn(b"**Merged**", self.readme.read_bytes())

    def test_adding_a_link_again_keeps_its_recorded_revert(self):
        self.cmd("add", REPO + "#4", "--title", "Reversed later", "--full", REPO + "!9")
        config = json.loads(self.cfg.read_bytes())
        config["entries"][0]["implementations"][0]["reverted_by"] = REPO + "!10"
        self.cfg.write_text(json.dumps(config))
        self.cmd("add", REPO + "#4", "--full", REPO + "!9")
        self.assertEqual(json.loads(self.cfg.read_bytes())["entries"], config["entries"])

    def test_changing_a_relation_keeps_the_order_of_the_links(self):
        self.cmd("add", REPO + "#4", "--title", "Ordered by hand")
        config = json.loads(self.cfg.read_bytes())
        by_hand = [
            {"ref": REPO + "!9", "relation": "full"},
            {"ref": REPO + "!10", "relation": "reference"},
        ]
        config["entries"][0]["implementations"] = by_hand
        self.cfg.write_text(json.dumps(config))
        self.cmd("add", REPO + "#4", "--partial", REPO + "!9")
        self.assertEqual(
            json.loads(self.cfg.read_bytes())["entries"][0]["implementations"],
            [{**by_hand[0], "relation": "partial"}, by_hand[1]],
        )

    def test_linking_a_test_moves_only_the_same_changes_tests_out_of_the_earlier_format(self):
        self.cmd(
            "add",
            REPO + "#4",
            "--title",
            "Two changes",
            "--full",
            REPO + "!9",
            "--full",
            REPO + "@" + SHA,
        )
        config = json.loads(self.cfg.read_bytes())
        of_the_pull_request, of_the_commit = (
            {"implementation": change, "revision": SHA, "path": path, "lines": [7, 11]}
            for change, path in (
                (REPO + "!9", "tests/pull.py"),
                (REPO + "@" + SHA, "tests/commit.py"),
            )
        )
        config["entries"][0]["regression_tests"] = [of_the_pull_request, of_the_commit]
        self.cfg.write_text(json.dumps(config))
        self.cmd("sync")
        for path in (b"tests/pull.py#L7-L11", b"tests/commit.py#L7-L11"):
            self.assertIn(path, self.readme.read_bytes())
        self.cmd("add", REPO + "#4", "--full", REPO + "!9", "--test", "tests/new.py")
        entry = json.loads(self.cfg.read_bytes())["entries"][0]
        self.assertEqual(entry["regression_tests"], [of_the_commit])
        self.assertEqual(entry["tests"], ["tests/new.py", "tests/pull.py#L7-L11"])
        self.assertEqual(entry["test_source"], {"change": REPO + "!9", "revision": SHA})
        self.cmd("build")
        for path in (b"tests/new.py", b"tests/pull.py#L7-L11", b"tests/commit.py#L7-L11"):
            self.assertIn(path, self.readme.read_bytes())

    def test_an_entry_added_after_the_last_sync_does_not_stop_the_review(self):
        self.cmd("sync")
        self.cmd("add", REPO + "#6", "--title", "Not read from GitHub yet", "--full", REPO + "!9")
        self.assertIn(REPO + "#5", self.cmd("review", "--all"))

    def test_excluding_twice_does_not_reformat_the_settings(self):
        self.cmd("exclude", REPO + "#4")
        by_hand = json.dumps(json.loads(self.cfg.read_bytes()), indent=7).encode()
        self.cfg.write_bytes(by_hand)
        self.cmd("exclude", REPO + "#4")
        self.assertEqual(self.cfg.read_bytes(), by_hand)

    def test_a_hidden_entry_is_not_edited(self):
        self.cmd("exclude", REPO + "#4")
        before = self.cfg.read_bytes()
        self.assertIn(
            "Restore the excluded subject", self.cmd("add", REPO + "#4", "--title", "A bug", rc=2)
        )
        self.assertEqual(self.cfg.read_bytes(), before)

    def test_exclusion_only_hides_named_subject_and_is_reversible(self):
        self.cmd(
            "add",
            REPO + "#4",
            "--title",
            "First issue",
            "--description",
            "Retained.",
            "--full",
            REPO + "!9",
        )
        self.cmd("add", REPO + "#5", "--title", "Second issue")
        self.cmd("sync")
        before = self.files()
        self.cmd("exclude", BASE + "/issues/4")
        self.assertEqual(self.files()[1:], before[1:])
        self.cmd("sync")
        doc = self.readme.read_bytes()
        self.assertNotIn(b"First issue", doc)
        self.assertIn(b"Second issue", doc)
        self.assertIn(b"Retained.", self.cfg.read_bytes())
        queue = self.cmd("review", "--all").splitlines()
        self.assertNotIn(REPO + "#4", queue)
        self.assertIn(REPO + "!9", queue)
        self.cmd("exclude", REPO + "#4", "--undo")
        self.cmd("sync")
        self.assertEqual(before, self.files())

    def test_pr_without_issue_requires_explicit_relationship(self):
        key = REPO + "!9"
        self.cmd("add", key, "--title", "A fix without an issue", rc=2)
        self.cmd("add", key, "--title", "A fix without an issue", "--partial", key)
        self.cmd("sync")
        doc = self.readme.read_bytes()
        self.assertIn(b"No linked issue", doc)
        self.assertNotIn(b"**Merged**", doc)
        self.assertIn(b"**Partial contribution**", doc)

    def test_opened_before_cutoff_but_updated_after_is_discovered_only_as_candidate(self):
        self.api.pulls = {
            9: {**pr(), "created_at": "2025-12-04T00:00:00Z", "updated_at": "2026-01-03T00:00:00Z"},
            10: {
                **pr(10),
                "created_at": "2025-12-04T00:00:00Z",
                "updated_at": "2025-12-31T00:00:00Z",
            },
        }
        get = self.api.get

        def timed_get(path, **kwargs):
            req = urlsplit(path)
            q = parse_qs(req.query).get("q", [""])[0]
            if req.path == "/search/issues" and "is:pr" in q:
                # Honor the actual requested time qualifier, not what the tool intends.
                comparisons = [f.split(":>=") for f in q.split() if ":>=" in f]
                rows = [
                    {**row, "pull_request": {}}
                    for row in self.api.pulls.values()
                    if all(
                        row[key + "_at"][:10] >= earliest_day for key, earliest_day in comparisons
                    )
                ]
                return {
                    "items": deepcopy(rows),
                    "total_count": len(rows),
                    "incomplete_results": False,
                }, False
            return get(path, **kwargs)

        with patch.object(self.api, "get", side_effect=timed_get):
            self.cmd("sync")
        queue = self.cmd("review", "--all").splitlines()
        self.assertIn(REPO + "!9", queue)
        self.assertNotIn(REPO + "!10", queue)
        self.assertNotIn(b"**Merged**", self.readme.read_bytes())
        self.assertIn(
            "\n## History\n\nNo bugs listed yet. Fixlog adds a bug when GitHub shows which of your changes closed it. "
            "You can also add one yourself.\n",
            self.readme.read_text(encoding="utf-8"),
        )
