"""The dated, read-only view uses the same contribution rules as the README."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fixlog.cli import main
from fixlog.model import validated_config, need_snapshot_for
from fixlog.render import render

REPO, FORK = "octo/project", "octo/fork"
DAY, LATER = "2026-01-01", "2026-02-03"
DIRECT, REFERENCED = REPO + "@" + "a" * 40, REPO + "@" + "b" * 40


class Today(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "data").mkdir()
        self.state = {
            "version": 1,
            "user": "octo",
            "user_id": 7,
            "verified": {},
            "items": {},
            "repos": {
                REPO: {"id": 23, "fork": False, "default_tip": "f" * 40},
                FORK: {"id": 24, "fork": True, "default_tip": "e" * 40},
            },
            "candidates": [REPO + "!99"],
        }
        self.config = {
            "version": 1,
            "user": "octo",
            "repositories": [REPO, FORK],
            "entries": [],
            "exclude": [REPO + "#9"],
        }
        self.observe(REPO + "!1", "merged-default")
        self.observe(REPO + "!3", "merged-default", date=LATER)
        self.observe(REPO + "!4", "merged-default", own=False)
        self.observe(REPO + "!5", "merged-default")
        self.observe(REPO + "!6", "merged-not-contained")
        self.observe(REPO + "!7", "merged-default")
        self.observe(REPO + "!8", "merged-default", own=False)
        self.observe(REPO + "!9", "merged-default")
        self.observe(REPO + "!10", "merged-other")
        self.observe(FORK + "!11", "merged-default")
        self.observe(DIRECT, "default")
        self.observe(REFERENCED, "default")
        self.issue(
            REPO + "#1", "First qualifying defect", self.link(REPO + "!1"), self.link(REPO + "!3")
        )
        self.issue(
            REPO + "#2",
            "Second qualifying defect",
            self.link(REPO + "!1"),
            self.link(REFERENCED, "reference"),
            state="reopened",
        )
        self.issue(REPO + "#4", "Another author", self.link(REPO + "!4"))
        self.issue(REPO + "#5", "Partial", self.link(REPO + "!5", "partial"))
        self.issue(REPO + "#6", "Historical only", self.link(REPO + "!6"))
        self.issue(REPO + "#7", "Reverted", dict(self.link(REPO + "!7"), reverted_by=REPO + "!8"))
        self.issue(REPO + "#9", "Excluded", self.link(REPO + "!9"))
        self.issue(REPO + "#10", "Another branch", self.link(REPO + "!10"))
        self.issue(REPO + "#11", "Closed report only")
        self.issue(FORK + "#1", "Fork only", self.link(FORK + "!11"))
        self.config["entries"].append(
            {"change": DIRECT, "title": "Direct commit", "implementations": [self.link(DIRECT)]}
        )
        self.save()
        (self.root / "README.md").write_text(
            "Personal notes; the read-only command does not need these."
        )

    def link(self, key, relation="full"):
        return {"ref": key, "relation": relation}

    def observe(self, key, state, *, own=True, date=DAY):
        row = {"state": state, "date": date, "own": own, "author_id": 7 if own else 8}
        if "@" in key or state.startswith("merged-"):
            row["sha"] = key.split("@")[1] if "@" in key else "d" * 40
        self.state["items"][key] = row

    def issue(self, key, title, *links, state="closed"):
        self.observe(key, state)
        self.config["entries"].append({"issue": key, "title": title, "implementations": links})

    def save(self):
        (self.root / "fixlog.json").write_text(json.dumps(self.config))
        (self.root / "data" / "records.json").write_text(json.dumps(self.state))

    def today(self, *args, rc=0):
        out, err = StringIO(), StringIO()
        with (
            redirect_stdout(out),
            redirect_stderr(err),
            patch("fixlog.cli.GitHub", side_effect=AssertionError("today must be offline")),
            patch(
                "fixlog.cli.writer_lock",
                side_effect=AssertionError("today must not take the writer lock"),
            ),
        ):
            self.assertEqual(main(["--root", str(self.root), "today", *args]), rc, err.getvalue())
        return out.getvalue() if rc == 0 else err.getvalue()

    def files(self):
        return {
            str(p.relative_to(self.root)): p.read_bytes()
            for p in self.root.rglob("*")
            if p.is_file()
        }

    def test_dated_readback_uses_true_subjects_and_preserves_shared_pr(self):
        before = self.files()
        self.assertEqual(
            self.today("--date", DAY).splitlines(),
            [
                f"Recorded fix activity for {DAY} UTC (saved observations):",
                REPO + "#1 | First qualifying defect (issue closed)",
                "  PR merge date: " + REPO + "!1",
                REPO + "#2 | Second qualifying defect (issue reopened)",
                "  PR merge date: " + REPO + "!1",
                DIRECT + " | Direct commit",
                "  Committer date, not landing date: " + DIRECT,
            ],
        )
        self.assertEqual(
            self.today("--date", LATER).splitlines(),
            [
                f"Recorded fix activity for {LATER} UTC (saved observations):",
                REPO + "#1 | First qualifying defect (issue closed)",
                "  PR merge date: " + REPO + "!3",
            ],
        )
        self.assertEqual(before, self.files())

    def test_dashboard_counts_each_eligible_record_once_at_its_latest_date(self):
        c = validated_config(json.loads((self.root / "fixlog.json").read_bytes()))
        state = self.state
        need_snapshot_for(c, state)
        c["entries"][0]["title"] += " | literal"
        doc = render(c, state)
        self.assertNotIn("Monthly activity", doc)
        # Moving only one credited direct change fills a third month.
        third = json.loads(json.dumps(state))
        third["items"][DIRECT]["date"] = "2026-03-01"
        three = render(c, third)
        self.assertLess(three.index("| Date | Project |"), three.index("### Monthly activity"))
        for month in ("2026-01", "2026-02", "2026-03"):
            self.assertIn(f"| {month} | 1 |", three)
        busy_month = json.loads(json.dumps(third))
        for number in range(100, 113):
            busy_month["items"][f"{REPO}!{number}"] = dict(third["items"][REPO + "!3"])
            busy_month["items"][f"{REPO}#{number}"] = dict(third["items"][REPO + "#1"])
            c["entries"].append(
                {
                    "issue": f"{REPO}#{number}",
                    "title": "One of many",
                    "implementations": [self.link(f"{REPO}!{number}")],
                }
            )
        self.assertRegex(render(c, busy_month), r"\| 2026-01 \| 1 \| `█+` \|")
        del c["entries"][-13:]
        self.assertIn("3 recorded fixes** across 1 public project.", doc)
        self.assertIn(r"First qualifying defect \| literal", doc)
        self.assertEqual(doc.count("<details>"), 1)
        table = doc.split("<details>", 1)[0]
        self.assertIn("| Date | Project | Problem | Fix | Test |", table)
        first = next(line for line in table.splitlines() if "First qualifying defect" in line)
        self.assertIn(f"[PR #3](https://github.com/{REPO}/pull/3)", first)
        self.assertNotIn("/pull/1", first)
        second = next(line for line in table.splitlines() if "Second qualifying defect" in line)
        self.assertIn(f"[PR #1](https://github.com/{REPO}/pull/1)", second)
        self.assertNotIn(REFERENCED.split("@")[1], table)
        self.assertNotIn("not established", doc)
        self.assertNotIn("fixlog review", doc)

    def test_older_still_credited_test_is_not_shown_beside_a_different_newer_fix(self):
        config = json.loads((self.root / "fixlog.json").read_bytes())
        e = config["entries"][0]
        path = "tests/test_first.py"
        e.update(
            test_source={
                "change": REPO + "!1",
                "revision": self.state["items"][REPO + "!1"]["sha"],
            },
            tests=[path],
        )
        text = render(validated_config(config), self.state)
        table, notes = text.split("<details>", 1)
        self.assertNotIn(path, table)
        self.assertIn(path, notes)
        self.assertIn("Linked test for [PR #1]", notes)

    def test_default_utc_date_empty_and_malformed_are_distinct(self):
        with patch("fixlog.cli.utc_today", return_value=DAY):
            self.assertEqual(self.today(), self.today("--date", DAY))
        self.assertIn("No qualifying changes recorded.", self.today("--date", "2026-01-02"))
        for bad in ("2026-02-29", "2026-1-01", "2026-01-01T00:00:00Z", ""):
            with self.subTest(bad=bad):
                self.assertIn("YYYY-MM-DD", self.today("--date", bad, rc=2))

    def test_missing_saved_implementation_is_not_an_empty_or_partial_day(self):
        del self.state["items"][REPO + "!3"]
        self.save()
        before = self.files()
        error = self.today("--date", DAY, rc=2)
        self.assertIn("Missing refreshed implementation", error)
        self.assertEqual(before, self.files())

    def test_a_missing_saved_revert_is_not_taken_for_no_revert(self):
        del self.state["items"][REPO + "!8"]
        self.save()
        self.assertIn("Missing refreshed revert", self.today("--date", DAY, rc=2))
