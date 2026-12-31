"""With "issue_titles" an entry that fixlog found by itself shows the title of its issue on GitHub."""

import json
from pathlib import Path
import tempfile
import unicodedata
import unittest
from unittest.mock import patch

from tests import test_cli as fixture
from tests.fake_github import FakeGitHub

COMPASS = "octo/compass"
ISSUE = f"{COMPASS}#4"
ISSUE_URL = f"https://github.com/{COMPASS}/issues/4"


class IssueTitles(unittest.TestCase):
    cli = fixture.Run.cli
    outputs = fixture.Run.outputs

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.github = FakeGitHub()
        self.github.add_account("octo")
        self.github.add_account("stranger")
        self.github.add_repository(COMPASS)
        self.github.add_issue(COMPASS, 4, by="stranger")
        self.github.add_commit(COMPASS, "octo", "Fixes #4")
        self.issue = self.github.issues[COMPASS, 4]
        github_patch = patch("fixlog.cli.GitHub", return_value=self.github)
        github_patch.start()
        self.addCleanup(github_patch.stop)
        self.save_settings()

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

    def sync(self, title=None, rc=0, **settings):
        if title is not None:
            self.issue["title"] = title
        self.save_settings(**settings)
        return self.cli("sync", rc=rc)

    def records(self):
        return json.loads(self.outputs()[0])

    def readme(self):
        return self.outputs()[1].decode()

    def assert_neutral_title(self):
        self.assertIn(f"| [Public issue \\#4]({ISSUE_URL}) |", self.readme())
        self.assertIn("\n### Public issue \\#4\n", self.readme())

    def test_the_table_and_the_notes_show_the_title_as_a_link_to_the_issue(self):
        self.sync("The needle points south", issue_titles=True)
        self.assertIn(f"| [The needle points south]({ISSUE_URL}) |", self.readme())
        self.assertIn(f"\n### [The needle points south]({ISSUE_URL})\n", self.readme())
        self.assertNotIn("Public issue", self.readme())

    def test_without_the_setting_no_title_reaches_the_log(self):
        for settings in ({}, {"issue_titles": False}):
            with self.subTest(settings=settings):
                self.sync("DO-NOT-EXPORT", **settings)
                self.assert_neutral_title()
                self.assertNotIn(b"DO-NOT-EXPORT", b"".join(self.outputs()))

    def test_the_setting_changes_nothing_but_the_titles(self):
        self.sync("The needle points south")
        records, readme = self.records(), self.readme()
        self.sync(issue_titles=True)
        titled_records = self.records()
        self.assertEqual(
            titled_records["auto"][ISSUE].pop("title"),
            "The needle points south",
        )
        self.assertEqual(titled_records, records)
        self.assertEqual(
            self.readme(),
            readme.replace(
                "### Public issue \\#4", f"### [The needle points south]({ISSUE_URL})"
            ).replace("Public issue \\#4", "The needle points south"),
        )

    def test_a_title_edited_on_github_follows_with_the_next_sync(self):
        self.sync("The needle points south", issue_titles=True)
        self.sync("The needle points north", issue_titles=True)
        self.assertIn("The needle points north", self.readme())
        self.assertNotIn("south", self.readme())

    def test_switched_off_again_the_title_leaves_the_readme_at_once_and_the_records_with_a_sync(
        self,
    ):
        self.sync("The needle points south", issue_titles=True)
        self.save_settings()
        self.cli("build")
        self.assert_neutral_title()
        self.sync()
        self.assert_neutral_title()
        self.assertNotIn("title", self.records()["auto"][ISSUE])

    def test_a_title_typed_by_hand_wins(self):
        entry = {"issue": ISSUE, "title": "My own words", "implementations": []}
        self.sync("The needle points south", issue_titles=True, entries=[entry])
        self.assertIn(f"| [My own words]({ISSUE_URL}) |", self.readme())
        self.assertIn("\n### My own words\n", self.readme())
        self.assertNotIn("south", self.readme())

    def test_with_a_title_typed_by_hand_the_one_on_github_stays_out_of_the_records(self):
        entry = {"issue": ISSUE, "title": "My own words", "implementations": []}
        self.sync("The needle points south", issue_titles=True, entries=[entry])
        before = self.outputs()
        self.assertNotIn(b"south", before[0])
        self.sync("The needle points north", issue_titles=True, entries=[entry])
        self.assertEqual(self.outputs(), before)

    def test_linking_a_test_leaves_the_title_to_github(self):
        self.sync("The needle points south", issue_titles=True)
        self.cli("add", ISSUE, "--test", "tests/test_needle.py")
        (entry,) = json.loads((self.root / "fixlog.json").read_text())["entries"]
        self.assertEqual(entry["title"], "Public issue #4")
        self.assertNotIn("placeholder", self.cli("review"))
        for title in ("The needle points south", "The needle points north"):
            with self.subTest(title=title):
                self.sync(title, issue_titles=True, entries=[entry])
                self.assertIn(f"| [{title}]({ISSUE_URL}) |", self.readme())
                self.assertIn(f"\n### [{title}]({ISSUE_URL})\n", self.readme())
                self.assertIn("/tests/test_needle.py)", self.readme())
        self.sync(entries=[entry])
        self.assert_neutral_title()

    def test_a_title_cannot_leave_its_link_or_its_table_cell(self):
        self.sync("a](https://evil.example) | <img src=x> `b` \\", issue_titles=True)
        shown = r"a\](https://evil.example) \| &lt;img src=x&gt; \`b\` \\"
        self.assertIn(f"| [{shown}]({ISSUE_URL}) |", self.readme())
        self.assertIn(f"\n### [{shown}]({ISSUE_URL})\n", self.readme())

    def test_a_title_that_one_plain_line_cannot_hold_stays_neutral(self):
        for title in ("left\u202eright", "two\nlines", " padded ", "x" * 241, "private \ue000"):
            with self.subTest(title=title):
                self.sync(title, issue_titles=True)
                self.assert_neutral_title()
                self.assertNotIn("title", self.records()["auto"][ISSUE])
                self.assertIn(f"fixlog add '{ISSUE}' --title ''", self.cli("review"))
        self.sync("x" * 240, issue_titles=True)
        self.assertIn("x" * 240, self.readme())
        self.assertNotIn("placeholder", self.cli("review"))

    def test_a_title_edited_into_one_that_cannot_be_used_leaves_the_log(self):
        self.sync("The needle points south", issue_titles=True)
        self.sync("x" * 241, issue_titles=True)
        self.assert_neutral_title()
        self.assertNotIn("title", self.records()["auto"][ISSUE])

    def test_a_character_newer_than_this_python_is_as_good_as_any_other(self):
        newer = "\u0378"
        self.assertEqual(unicodedata.category(newer), "Cn", "Python knows this character by now")
        self.sync(f"The needle {newer}", issue_titles=True)
        self.assertIn(f"| [The needle {newer}]({ISSUE_URL}) |", self.readme())
        self.cli("check")

    def test_a_second_sync_with_nothing_new_changes_nothing(self):
        for layout in ("table", "list"):
            with self.subTest(layout=layout):
                with patch("fixlog.cli.utc_today", return_value="2026-01-20"):
                    self.sync("The needle points south", issue_titles=True, layout=layout)
                before = self.outputs()
                with patch("fixlog.cli.utc_today", return_value="2026-01-21"):
                    self.sync(issue_titles=True, layout=layout)
                self.assertEqual(self.outputs(), before)

    def test_every_sign_of_markdown_in_a_title_is_shown_and_does_nothing(self):
        self.sync('~~old~~ *a* _b_ #1 "it\'s" <i> &', issue_titles=True)
        shown = r"\~\~old\~\~ \*a\* \_b\_ \#1 &quot;it&#x27;s&quot; &lt;i&gt; &amp;"
        self.assertIn(f"| [{shown}]({ISSUE_URL}) |", self.readme())

    def test_a_malformed_title_stops_the_sync_and_keeps_the_log(self):
        self.sync("The needle points south", issue_titles=True)
        before = self.outputs()
        for title in (None, "", 7, ["a title"], {"a": "title"}):
            with self.subTest(title=title):
                self.issue["title"] = title
                self.assertIn("Malformed title of an issue.", self.sync(rc=2, issue_titles=True))
                self.assertEqual(self.outputs(), before)
        del self.issue["title"]
        self.assertIn("Malformed title of an issue.", self.sync(rc=2, issue_titles=True))
        self.assertEqual(self.outputs(), before)
        self.sync()

    def test_a_suggested_link_shows_no_title(self):
        self.github.add_issue(COMPASS, 5, by="stranger")
        self.github.merge_pull(COMPASS, 6, by="octo", body="For #5")
        self.github.pulls[COMPASS, 6]["body"] = "Fixes #5"
        self.github.close_issue(COMPASS, 5, by="stranger", at="2026-01-12T12:00:00Z")
        self.sync("The needle points south", issue_titles=True)
        self.assertIn(f"fixlog add '{COMPASS}#5'", self.cli("review"))
        self.assertNotIn("DO-NOT-EXPORT", self.cli("review") + self.readme())
        self.assertNotIn(b"DO-NOT-EXPORT", self.outputs()[0])
        self.assertIn(
            "A new entry needs an explicit --title.",
            self.cli("add", f"{COMPASS}#5", "--full", f"{COMPASS}!6", rc=2),
        )

    def test_records_with_an_unprintable_title_are_refused(self):
        self.sync("The needle points south", issue_titles=True)
        records = self.records()
        for title in ("two\nlines", "", 7, None):
            with self.subTest(title=title):
                records["auto"][ISSUE]["title"] = title
                (self.root / "data/records.json").write_text(json.dumps(records))
                self.assertIn("Invalid saved issue title.", self.cli("check", rc=2))

    def test_only_true_and_false_are_values(self):
        for value in (1, 0, "true", None, "yes"):
            with self.subTest(value=value):
                self.assertIn(
                    'The "issue_titles" must be true or false.', self.sync(rc=2, issue_titles=value)
                )
