"""With "months" the README lists only the last calendar months. The records keep every fix, and a sync still reads it."""

import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from tests import test_cli as fixture
from tests.fake_github import FakeGitHub

COMPASS = "octo/compass"


class Months(unittest.TestCase):
    cli = fixture.Run.cli
    outputs = fixture.Run.outputs

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.github = FakeGitHub()
        self.github.add_account("octo")
        self.github.add_repository(COMPASS)
        for number, day in enumerate(
            ("2025-11-30", "2025-12-31", "2026-01-01", "2026-02-28", "2026-03-15"), 1
        ):
            self.fix(number, day)
        github_patch = patch("fixlog.cli.GitHub", return_value=self.github)
        github_patch.start()
        self.addCleanup(github_patch.stop)
        self.save_settings()

    def fix(self, number, day):
        self.github.add_issue(COMPASS, number, by="octo", at="2025-11-01T12:00:00Z")
        self.github.add_commit(COMPASS, "octo", f"Fixes #{number}", at=f"{day}T12:00:00Z")

    def save_settings(self, **settings):
        config = {
            "version": 1,
            "user": "octo",
            "repositories": ["octo/*"],
            "entries": [],
            "exclude": [],
            **settings,
        }
        (self.root / "fixlog.json").write_text(json.dumps(config))

    def sync(self, *, on="2026-03-20", **settings):
        self.save_settings(**settings)
        with patch("fixlog.cli.utc_today", return_value=on):
            return self.cli("sync")

    def readme(self):
        return self.outputs()[1].decode()

    def listed_issues(self):
        table = self.readme().split("## History")[1].split("<details>")[0]
        return sorted(int(number) for number in re.findall(rf"{COMPASS}/issues/(\d+)\)", table))

    def test_it_counts_calendar_months_back_from_the_saved_check(self):
        for months, expected in (
            (1, [5]),
            (2, [4, 5]),
            (3, [3, 4, 5]),
            (4, [2, 3, 4, 5]),
            (5, [1, 2, 3, 4, 5]),
            (1200, [1, 2, 3, 4, 5]),
        ):
            with self.subTest(months=months):
                self.sync(months=months)
                self.assertEqual(self.listed_issues(), expected)

    def test_twelve_months_are_one_calendar_year(self):
        self.sync(months=12, on="2026-12-31")
        self.assertEqual(self.listed_issues(), [3, 4, 5])
        self.sync(months=13, on="2026-12-31")
        self.assertEqual(self.listed_issues(), [2, 3, 4, 5])

    def test_one_month_lists_the_whole_saved_check_month_and_no_later_months(self):
        self.fix(6, "2026-04-01")
        for layout in ("table", "list"):
            with self.subTest(layout=layout):
                self.sync(months=1, on="2026-02-01", layout=layout)
                self.assertEqual(self.listed_issues(), [4])
                self.assertIn(
                    "has **1 recorded fix** since 2026-02-01 across 1 public project, and 6 in all.",
                    self.readme(),
                )
                self.assertNotIn("### Monthly activity", self.readme())

                self.save_settings(layout=layout)
                self.cli("build")
                self.assertEqual(self.listed_issues(), [1, 2, 3, 4, 5, 6])

    def test_the_months_across_new_year_end_at_the_saved_check_month(self):
        for layout in ("table", "list"):
            with self.subTest(layout=layout):
                self.sync(months=3, on="2026-01-01", layout=layout)
                self.assertEqual(self.listed_issues(), [1, 2, 3])
                self.assertIn("has **3 recorded fixes** since 2025-11-01", self.readme())
                self.assertEqual(
                    re.findall(r"^\| (\d{4}-\d\d) \| 1 \|", self.readme(), re.MULTILINE),
                    ["2026-01", "2025-12", "2025-11"],
                )

    def test_a_list_that_starts_before_the_year_1000_has_every_fix_of_its_months(self):
        self.fix(6, "0999-11-30")
        self.fix(7, "0999-12-31")
        self.fix(8, "1000-01-01")
        self.sync(months=2, on="1000-01-31")
        self.assertEqual(self.listed_issues(), [7, 8])
        self.assertIn("has **2 recorded fixes** since 0999-12-01", self.readme())

    def test_a_list_longer_than_the_calendar_starts_in_january_of_the_year_1(self):
        self.fix(6, "0001-01-01")
        for checked in ("0001-02-28", "0100-11-30", "0100-12-31"):
            with self.subTest(checked=checked):
                self.sync(months=1200, on=checked)
                self.assertEqual(self.listed_issues(), [6])
                self.assertIn("has **1 recorded fix** since 0001-01-01", self.readme())

    def test_the_readme_moves_on_with_the_month_of_the_saved_check_and_not_before(self):
        self.sync(months=1, on="2026-03-20")
        march = self.outputs()
        self.sync(months=1, on="2026-03-31")
        self.assertEqual(self.outputs(), march)
        with patch("fixlog.cli.utc_today", return_value="2026-04-01"):
            self.cli("check")
            self.cli("build")
        self.assertEqual(self.outputs(), march)
        self.sync(months=1, on="2026-04-01")
        self.assertEqual(self.listed_issues(), [])

    def test_the_first_sentence_says_since_when_and_how_many_there_are_in_all(self):
        self.sync(months=3)
        self.assertIn(
            "has **3 recorded fixes** since 2026-01-01 across 1 public project, and 5 in all. ",
            self.readme(),
        )

    def test_the_first_sentence_counts_the_projects_of_the_listed_fixes_only(self):
        self.github.add_repository("octo/lamp")
        self.github.add_issue("octo/lamp", 1, by="octo", at="2025-11-01T12:00:00Z")
        self.github.add_commit("octo/lamp", "octo", "Fixes #1", at="2025-11-20T12:00:00Z")
        self.sync(months=1)
        self.assertIn("across 1 public project,", self.readme())
        self.sync(months=5)
        self.assertIn("across 2 public projects,", self.readme())

    def test_an_entry_without_a_finished_fix_is_listed_but_not_counted(self):
        self.github.add_issue(COMPASS, 6, by="octo", at="2026-03-02T12:00:00Z")
        entry = {"issue": f"{COMPASS}#6", "title": "The lid is loose", "implementations": []}
        self.sync(months=1, entries=[entry])
        self.assertEqual(self.listed_issues(), [5, 6])
        self.assertIn("has **1 recorded fix** since 2026-03-01", self.readme())
        self.assertIn("and 5 in all.", self.readme())

    def test_without_the_setting_every_fix_is_listed(self):
        self.sync()
        self.assertEqual(self.listed_issues(), [1, 2, 3, 4, 5])
        self.assertIn("has **5 recorded fixes** across 1 public project. ", self.readme())

    def test_the_notes_and_the_monthly_table_show_the_listed_fixes_only(self):
        self.sync(months=3)
        notes = self.readme().split("<details>")[1]
        self.assertEqual(re.findall(r"### Public issue \\#(\d+)", notes), ["5", "4", "3"])
        self.assertEqual(
            re.findall(r"^\| (\d{4}-\d\d) \| 1 \|", notes, re.MULTILINE),
            ["2026-03", "2026-02", "2026-01"],
        )

    def test_no_part_of_the_readme_shows_an_entry_from_after_the_month_of_the_saved_check(self):
        self.github.add_issue(COMPASS, 6, by="octo", at="2026-04-02T12:00:00Z")
        unfinished = {"issue": f"{COMPASS}#6", "title": "The lid is loose", "implementations": []}
        self.github.add_repository("octo/lamp")
        self.github.add_issue("octo/lamp", 1, by="octo", at="2026-04-01T12:00:00Z")
        self.github.add_commit("octo/lamp", "octo", "Fixes #1", at="2026-04-03T12:00:00Z")
        self.sync(months=3, on="2026-02-01", entries=[unfinished])
        self.assertIn(
            "has **3 recorded fixes** since 2025-12-01 across 1 public project, and 6 in all.",
            self.readme(),
        )
        self.assertEqual(self.listed_issues(), [2, 3, 4])
        notes = self.readme().split("<details>")[1]
        self.assertEqual(re.findall(r"### Public issue \\#(\d+)", notes), ["4", "3", "2"])
        self.assertEqual(
            re.findall(r"^\| (\d{4}-\d\d) \| 1 \|", notes, re.MULTILINE),
            ["2026-02", "2026-01", "2025-12"],
        )

    def test_a_readme_without_a_fix_in_these_months_says_how_to_list_every_fix(self):
        for checked, when in (("2026-05-02", "older"), ("2025-10-01", "later")):
            with self.subTest(fixes=when):
                self.sync(months=1, on=checked)
                readme = self.readme()
                self.assertIn(f"has **0 recorded fixes** since {checked[:7]}-01", readme)
                self.assertIn("and 5 in all.", readme)
                self.assertIn(
                    "Nothing to list in these months. The records keep every entry, "
                    'and without "months" the README lists them all.',
                    readme,
                )
                self.assertNotIn("No bugs listed yet", readme)

                self.save_settings()
                self.cli("build")
                self.assertEqual(self.listed_issues(), [1, 2, 3, 4, 5])

    def test_a_new_log_without_any_fix_says_so_with_the_setting_too(self):
        self.github.issues.clear()
        self.sync(months=1)
        self.assertIn("No bugs listed yet.", self.readme())

    def test_the_records_are_the_same_with_and_without_it(self):
        self.sync()
        records = self.outputs()[0]
        self.sync(months=1)
        self.assertEqual(self.outputs()[0], records)
        self.sync()
        self.assertEqual(self.listed_issues(), [1, 2, 3, 4, 5])

    def test_an_older_fix_that_no_longer_holds_still_leaves_the_records(self):
        self.sync(months=1)
        self.github.issues[COMPASS, 1].update(state="open", state_reason="reopened", closed_at=None)
        self.assertIn(
            f"No longer counted: https://github.com/{COMPASS}/issues/1", self.sync(months=1)
        )
        self.assertIn("and 4 in all.", self.readme())
        self.assertNotIn(f"{COMPASS}#1", json.loads(self.outputs()[0])["auto"])

    def test_an_entry_of_ones_own_leaves_the_list_too_but_not_the_commands(self):
        entry = {"issue": f"{COMPASS}#2", "title": "The needle sticks", "implementations": []}
        self.sync(months=1, entries=[entry])
        self.assertNotIn("The needle sticks", self.readme())
        self.assertIn("The needle sticks", self.cli("today", "--date", "2025-12-31"))
        self.assertIn(f"{COMPASS}#1", self.cli("review"))

    def test_records_from_before_check_dates_were_saved_list_everything(self):
        self.sync(months=1)
        records = json.loads(self.outputs()[0])
        del records["checked"]
        (self.root / "data" / "records.json").write_text(json.dumps(records))
        self.cli("build")
        self.assertEqual(self.listed_issues(), [1, 2, 3, 4, 5])

    def test_a_value_that_is_no_number_of_months_is_refused(self):
        self.sync()
        before = self.outputs()
        for value in (0, -1, 1.5, 1201, True, "12", None, [12]):
            with self.subTest(value=value):
                self.save_settings(months=value)
                self.assertIn(
                    'The "months" must be a whole number from 1 to 1200, such as 12.',
                    self.cli("sync", rc=2),
                )
                self.assertEqual(self.outputs(), before)


if __name__ == "__main__":
    unittest.main()
