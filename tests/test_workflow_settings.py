"""Settings can stand in the log's workflow file. GitHub hands them over, and the records keep them for a computer."""

import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from fixlog.themes import THEMES
from fixlog.workflow_settings import SETTING_PARSERS
from tests import test_cli as fixture
from tests.fake_github import FakeGitHub

WORKFLOW_PATH = ".github/workflows/fixlog.yml"


def workflow_text(values, *, cron="37 8 * * *", version="a" * 40):
    lines = [
        "name: Fixlog",
        "on:",
        "  schedule:",
        f"    - cron: '{cron}'",
        "jobs:",
        "  fixlog:",
        f"    uses: jguida941/fixlog/.github/workflows/fixlog.yml@{version}",
        "    with:",
        *(f"      {name}: {value}" for name, value in values.items()),
    ]
    return "\n".join(lines) + "\n"


class WorkflowSettings(unittest.TestCase):
    cli = fixture.Run.cli
    outputs = fixture.Run.outputs

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.workflow = self.root / WORKFLOW_PATH
        self.workflow.parent.mkdir(parents=True)
        self.github = FakeGitHub()
        self.github.add_account("octo")
        self.github.add_account("guild", "Organization")
        for name in ("octo/compass", "octo/lamp", "guild/bridge"):
            self.github.add_repository(name)
            self.github.add_issue(name, 4, by="octo")
            self.github.add_commit(name, "octo", "Fixes #4")
        github_patch = patch("fixlog.cli.GitHub", return_value=self.github)
        github_patch.start()
        self.addCleanup(github_patch.stop)

    def on_github(self, *command, rc=0, owner="Octo", handed_over=None, **values):
        """Run a command as the Fixlog workflow does. GitHub hands over every input, as empty text when it isn't set."""
        if handed_over is None:
            self.workflow.write_text(workflow_text(values))
            handed_over = json.dumps(
                {"user": "", "repositories": "", "since": "", "bug_labels": "", **values}
            )
        with patch.dict(
            "os.environ",
            {
                "FIXLOG_WORKFLOW_INPUTS": handed_over,
                "GITHUB_REPOSITORY_OWNER": owner,
                "GITHUB_WORKFLOW_REF": f"{owner}/log/{WORKFLOW_PATH}@refs/heads/main",
            },
        ):
            return self.cli(*command, rc=rc)

    def records(self):
        return json.loads(self.outputs()[0])

    def counted(self):
        return self.records()["counted"]

    def write_fixlog_json(self, **content):
        (self.root / "fixlog.json").write_text(
            json.dumps({"version": 1, "entries": [], "exclude": [], **content})
        )

    def test_without_any_value_the_log_covers_its_owners_public_repositories(self):
        self.on_github("sync")
        self.on_github("check")
        self.assertEqual(self.counted(), ["octo/compass#4", "octo/lamp#4"])
        self.assertFalse((self.root / "fixlog.json").exists())

    def test_the_readme_links_only_to_files_that_the_log_has(self):
        def linked_files():
            files = re.findall(r"\]\((?!https://)([^)]+)\)", (self.root / "README.md").read_text())
            self.assertEqual([name for name in files if not (self.root / name).is_file()], [])
            return files

        self.on_github("sync")
        self.assertEqual(linked_files(), [WORKFLOW_PATH, "data/records.json"])
        self.write_fixlog_json()
        self.on_github("sync")
        self.assertEqual(linked_files(), ["fixlog.json", "data/records.json"])

    def test_the_values_of_the_workflow_are_used(self):
        self.github.add_issue("octo/lamp", 5, by="octo", labels=("defect",))
        self.github.add_commit("octo/lamp", "octo", "Fixes #5", at="2026-02-01T12:00:00Z")
        for values, expected in (
            ({"repositories": "octo/lamp"}, ["octo/lamp#4"]),
            (
                {"repositories": "octo/lamp, https://github.com/Octo/Compass"},
                ["octo/compass#4", "octo/lamp#4"],
            ),
            ({"repositories": "octo/lamp\nocto/compass\n"}, ["octo/compass#4", "octo/lamp#4"]),
            ({"repositories": "guild/*", "user": "@Octo"}, ["guild/bridge#4"]),
            ({"since": "2026-01-15"}, []),
            ({"bug_labels": "bug, Defect"}, ["octo/compass#4", "octo/lamp#4", "octo/lamp#5"]),
        ):
            with self.subTest(values=values):
                self.on_github("sync", **values)
                self.assertEqual(self.counted(), expected)
                (self.root / "data/records.json").unlink()

    def test_the_months_of_the_workflow_are_a_whole_number(self):
        self.on_github("sync")
        before = self.outputs()
        for text in ("twelve", "0", "-3", "1.5", "12 months", "true", "1201", "9" * 5000):
            with self.subTest(text=text[:20]):
                self.assertIn('The "months" must be', self.on_github("sync", rc=2, months=text))
                self.assertEqual(self.outputs(), before)
        self.on_github("sync", months=" 1 ")
        self.assertEqual(self.records()["workflow"]["values"], {"months": 1})
        self.assertIn(b"has **0 recorded fixes** since ", self.outputs()[1])
        self.assertEqual(self.counted(), ["octo/compass#4", "octo/lamp#4"])

    def test_the_workflow_can_leave_out_fixes_with_only_commits_by_others(self):
        self.on_github("sync")
        before = self.outputs()
        for text in ("yes", "0", "claude"):
            with self.subTest(text=text):
                self.assertIn(
                    'The "skip_if_all_commits_by_others" must be true or false.',
                    self.on_github("sync", rc=2, skip_if_all_commits_by_others=text),
                )
                self.assertEqual(self.outputs(), before)
        for text, value in ((" TRUE ", True), ("false", False)):
            with self.subTest(text=text):
                self.on_github("sync", skip_if_all_commits_by_others=text)
                self.assertIs(
                    self.records()["workflow"]["values"]["skip_if_all_commits_by_others"], value
                )

    def test_the_issue_titles_of_the_workflow_are_true_or_false(self):
        self.on_github("sync")
        before = self.outputs()
        for text in ("yes", "1", "on", "true false", "truee"):
            with self.subTest(text=text):
                self.assertIn(
                    'The "issue_titles" must be true or false.',
                    self.on_github("sync", rc=2, issue_titles=text),
                )
                self.assertEqual(self.outputs(), before)
        for text, value in (("true", True), (" True ", True), ("false", False), ("FALSE", False)):
            with self.subTest(text=text):
                self.on_github("sync", issue_titles=text)
                self.assertEqual(self.records()["workflow"]["values"], {"issue_titles": value})
                self.assertEqual(
                    b"| [DO-NOT-EXPORT: title of issue 4](" in self.outputs()[1], value
                )

    def test_the_layout_of_the_workflow_is_a_table_a_list_or_cards(self):
        self.on_github("sync")
        table = self.outputs()
        for text in ("grid", "true", "table, list", "lists", "card"):
            with self.subTest(text=text):
                self.assertIn(
                    'The "layout" must be "table", "list" or "cards".',
                    self.on_github("sync", rc=2, layout=text),
                )
                self.assertEqual(self.outputs(), table)
        for text, value in (
            ("list", "list"),
            (" Cards ", "cards"),
            (" List ", "list"),
            ("table", "table"),
        ):
            with self.subTest(text=text):
                self.on_github("sync", layout=text)
                self.assertEqual(self.records()["workflow"]["values"], {"layout": value})
                self.assertEqual(
                    b"**compass** \xc2\xb7 Jan 10, 2026<br>" in self.outputs()[1], value == "list"
                )
                self.assertEqual(b"| Date | Project |" in self.outputs()[1], value == "table")
                cards = list((self.root / "data").glob("card-*.*-light.svg"))
                self.assertEqual(len(cards), len(self.counted()) if value == "cards" else 0)

    def test_the_workflow_turns_the_charts_on_and_off_and_names_their_theme(self):
        pictures = [
            self.root / "data" / f"fixes-over-time-{mode}.svg" for mode in ("light", "dark")
        ]
        self.on_github("sync")
        without_charts = self.outputs()[1]
        for name, texts, message in (
            ("charts", ("yes", "1", "github"), 'The "charts" must be true or false.'),
            ("theme", ("dark", "true"), 'The "theme" must be "github" or "tokyo-night".'),
        ):
            for text in texts:
                with self.subTest(name=name, text=text):
                    self.assertIn(message, self.on_github("sync", rc=2, **{name: text}))
                    self.assertEqual(self.outputs()[1], without_charts)
        for values, saved, theme in (
            ({"charts": "true"}, {"charts": True}, "github"),
            (
                {"charts": " True ", "theme": " Tokyo-Night "},
                {"charts": True, "theme": "tokyo-night"},
                "tokyo-night",
            ),
            ({"charts": "false"}, {"charts": False}, None),
            ({"theme": "tokyo-night"}, {"theme": "tokyo-night"}, None),
        ):
            with self.subTest(values=values):
                self.on_github("sync", **values)
                self.assertEqual(self.records()["workflow"]["values"], saved)
                if theme is None:
                    self.assertEqual([path for path in pictures if path.exists()], [])
                    self.assertEqual(self.outputs()[1], without_charts)
                    continue
                self.assertIn(b"<picture>", self.outputs()[1])
                for path, colors in zip(pictures, THEMES[theme].values()):
                    self.assertIn(colors.accent, path.read_text())

    def test_the_workflow_sets_colors_as_a_user_types_them(self):
        """The first text is what stands in the file, and the second is what YAML makes of it and GitHub hands over."""
        light, dark = [
            self.root / "data" / f"fixes-over-time-{mode}.svg" for mode in ("light", "dark")
        ]
        for typed, text, colors in (
            ("purple", "purple", ("#8250df", "#a371f7")),
            ('"#0a1f44, #ffd400"', "#0a1f44, #ffd400", ("#0a1f44", "#ffd400")),
            ("'#8250DF'", "#8250DF", ("#8250df", "#8250df")),
        ):
            with self.subTest(typed=typed):
                self.workflow.write_text(workflow_text({"charts": "true", "color": typed}))
                self.on_github("sync", handed_over=json.dumps({"charts": "true", "color": text}))
                for path, color in zip((light, dark), colors):
                    self.assertIn(color, path.read_text())
                self.assertEqual(self.records()["workflow"]["values"]["color"], text)
                self.cli("check")
                self.write_fixlog_json(color=text)
                self.on_github("sync", handed_over=json.dumps({"charts": "true", "color": text}))
                (self.root / "fixlog.json").unlink()

    def test_a_color_without_quotes_is_named_and_not_ignored(self):
        """YAML reads a # after a space as the start of a comment, so the setting reaches Fixlog without its value."""
        self.on_github("sync", charts="true")
        before = self.outputs()
        for name in ("color", "background_color", "secondary_text_color", "theme"):
            for typed, code in (
                ("#8250df", "#8250df"),
                (" #8250DF  ", "#8250DF"),
                ("#8250df # my purple", "#8250df"),
                ("#0a1f44, #ffd400", "#0a1f44, #ffd400"),
                ("#8250df, blue", "#8250df, blue"),
                ("#fff", "#fff"),
            ):
                with self.subTest(name=name, typed=typed):
                    self.workflow.write_text(workflow_text({"charts": "true", name: typed}))
                    for handed_over in ({"charts": "true", name: ""}, {"charts": "true"}):
                        message = self.on_github("sync", rc=2, handed_over=json.dumps(handed_over))
                        self.assertIn(
                            f'Put the value of "{name}" in quotes: {name}: "{code}". '
                            "Without them, YAML reads the # as the start of a comment.",
                            message,
                        )
                    self.assertEqual(self.outputs(), before)

    def test_a_comment_after_a_color_setting_does_no_harm(self):
        for name in ("color", "theme"):
            for typed in ("  # my color later", "", "# add mine later", "#add mine later", "#"):
                with self.subTest(name=name, typed=typed):
                    self.workflow.write_text(workflow_text({"charts": "true", name: typed}))
                    self.on_github("sync", handed_over=json.dumps({"charts": "true", name: ""}))
                    self.assertEqual(self.records()["workflow"]["values"], {"charts": True})
        self.workflow.write_text(
            workflow_text({"color": "purple # was #8250df", "theme": "github # color: #8250df"})
        )
        self.on_github("sync", handed_over='{"color": "purple", "theme": "github"}')

    def test_another_setting_alone_keeps_the_day_and_the_facts_of_the_saved_check(self):
        self.github.add_issue("octo/lamp", 6, by="octo")
        with patch("fixlog.cli.utc_today", return_value="2026-03-02"):
            self.on_github("sync")
        first = self.records()
        # A new issue and a moved branch alone are no reason to save. A new setting is saved with the new issue.
        self.github.add_issue("octo/lamp", 7, by="octo")
        self.github.add_commit("octo/lamp", "guild", "Unrelated")
        for day, values in (("2026-03-05", {"layout": "list"}), ("2026-03-06", {"months": "3"})):
            with self.subTest(values=values):
                with patch("fixlog.cli.utc_today", return_value=day):
                    self.assertEqual(self.on_github("sync", "--changes-only", **values), "")
                saved = self.records()
                self.assertEqual(list(saved["workflow"]["values"]), list(values))
                self.assertCountEqual(saved["candidates"], [*first["candidates"], "octo/lamp#7"])
                for changed in ("workflow", "candidates"):
                    saved[changed] = first[changed]
                self.assertEqual(saved, first)
                self.assertIn(b"Last saved check: 2026-03-02 (UTC)", self.outputs()[1])
                self.cli("check")

    def test_review_lists_what_another_setting_finds(self):
        for before, after, found in (
            ({"repositories": "octo/*"}, {"repositories": "octo/*, octo/lamp"}, "octo/lamp@"),
            ({"since": "2026-01-01"}, {"since": "2025-01-01"}, "octo/lamp#9"),
        ):
            with self.subTest(after=after):
                self.setUp()
                self.github.add_commit("octo/lamp", "octo", "Ordinary work")
                self.github.add_issue("octo/lamp", 9, by="octo", at="2025-11-01T00:00:00Z")
                self.on_github("sync", **before)
                self.assertNotIn(found, self.cli("review", "--all"))
                self.on_github("sync", "--changes-only", **after)
                self.assertIn(found, self.cli("review", "--all"))

    def test_another_setting_with_new_facts_or_in_a_new_month_saves_the_check(self):
        for day, issue_closed_since in (("2026-04-01", None), ("2026-03-05", 6)):
            with self.subTest(day=day, issue_closed_since=issue_closed_since):
                self.github.add_issue("octo/lamp", 6, by="octo")
                with patch("fixlog.cli.utc_today", return_value="2026-03-02"):
                    self.on_github("sync")
                self.assertNotIn("octo/lamp#6", self.counted())
                if issue_closed_since:
                    self.github.add_commit("octo/lamp", "octo", f"Fixes #{issue_closed_since}")
                with patch("fixlog.cli.utc_today", return_value=day):
                    self.on_github("sync", "--changes-only", layout="list")
                self.assertEqual(self.records()["checked"], day)
                self.assertEqual(self.records()["workflow"]["values"], {"layout": "list"})
                self.assertEqual("octo/lamp#6" in self.counted(), bool(issue_closed_since))

    def test_a_computer_uses_the_values_that_github_handed_over(self):
        for values in (
            {},
            {"repositories": "octo/lamp"},
            {"months": "1"},
            {"issue_titles": "true"},
            {"skip_if_all_commits_by_others": "true"},
            {"layout": "list"},
            {"layout": "cards"},
            {"charts": "true"},
            {"charts": "true", "theme": "tokyo-night"},
        ):
            with self.subTest(values=values):
                self.on_github("sync", **values)
                from_github = self.outputs()
                for command in ("check", "build", "sync", "review", "today"):
                    self.cli(command)
                self.assertEqual(self.outputs(), from_github)

    def test_a_changed_workflow_file_stops_a_computer_until_github_has_run_it(self):
        self.on_github("sync")
        before = self.outputs()
        self.workflow.write_text(workflow_text({"repositories": "octo/lamp"}))
        for command in (
            ("check",),
            ("build",),
            ("sync",),
            ("review",),
            ("today",),
            ("exclude", "octo/lamp#4"),
        ):
            with self.subTest(command=command):
                self.assertIn(f"{WORKFLOW_PATH} has changed", self.cli(*command, rc=2))
        self.assertEqual(self.outputs(), before)
        self.on_github("sync", repositories="octo/lamp")
        self.cli("check")

    def test_another_time_version_or_line_ending_is_not_another_setting(self):
        self.on_github("sync", repositories="octo/lamp")
        text = workflow_text({"repositories": "octo/lamp"}, cron="5 9 * * *", version="v1")
        time_zone = '\n      timezone: "Asia/Tokyo" # your own time zone\njobs:'
        for changed_text in (
            text,
            text.replace("\n", "\r\n"),
            text.replace("\njobs:", time_zone),
        ):
            with self.subTest(changed_text=changed_text):
                self.workflow.write_bytes(changed_text.encode())
                self.cli("check")

    def test_another_value_of_any_setting_is_another_setting(self):
        settings = {
            "user": "octo",
            "repositories": "octo/*",
            "since": "2025-12-01",
            "bug_labels": "bug",
            "months": "12",
            "issue_titles": "true",
            "skip_if_all_commits_by_others": "true",
            "layout": "table",
            "charts": "true",
            "theme": "github",
            "color": "purple",
            "text_color": "#000000, #ffffff",
            "secondary_text_color": "gray",
            "border_color": "blue",
            "background_color": "#fff8e7, #0d1117",
        }
        self.assertEqual(set(settings), set(SETTING_PARSERS))
        self.on_github("sync", **settings)
        self.cli("check")
        for name, value in settings.items():
            with self.subTest(setting=name):
                self.workflow.write_text(workflow_text(settings | {name: f"{value}0"}))
                self.assertIn(f"{WORKFLOW_PATH} has changed", self.cli("check", rc=2))

    def test_a_setting_in_both_files_has_to_agree(self):
        self.write_fixlog_json(repositories=["octo/lamp"])
        self.on_github("sync", repositories="octo/lamp")
        self.assertIn(
            '"repositories" has one value',
            self.on_github("sync", rc=2, repositories="octo/compass"),
        )
        self.on_github("sync", repositories="octo/lamp")
        self.write_fixlog_json(repositories=["octo/lamp"], since="2026-01-01")
        self.cli("check")
        self.write_fixlog_json(repositories=["octo/compass"])
        self.assertIn('"repositories" has one value', self.cli("check", rc=2))

    def test_an_edit_on_a_computer_writes_no_setting_into_fixlog_json(self):
        self.on_github("sync")
        self.cli("add", "octo/lamp#4", "--title", "The lamp flickered")
        self.cli("exclude", "octo/compass#4")
        fixlog_json = json.loads((self.root / "fixlog.json").read_text())
        self.assertEqual(sorted(fixlog_json), ["entries", "exclude", "version"])
        self.on_github("sync")
        self.assertIn(b"The lamp flickered", self.outputs()[1])
        self.assertNotIn(b"compass", self.outputs()[1])

    def test_an_organizations_log_asks_for_a_persons_login(self):
        message = self.on_github("sync", rc=2, owner="guild")
        self.assertIn('"guild" is an organization', message)
        self.assertIn('"user"', message)
        self.on_github("sync", owner="guild", user="octo")
        self.assertEqual(self.counted(), ["guild/bridge#4"])

    def test_a_computer_without_any_settings_says_where_they_can_come_from(self):
        for content, expected in (
            (None, "There is no fixlog.json here."),
            ({}, 'has no "user" and "repositories"'),
            ({"user": "octo"}, 'has no "repositories"'),
        ):
            with self.subTest(content=content):
                if content is not None:
                    self.write_fixlog_json(**content)
                message = self.cli("sync", rc=2)
                self.assertIn(expected, message)
                self.assertIn("pull", message)
        self.assertEqual(self.github.requested_paths, [])

    def test_records_that_hold_no_usable_settings_are_named_and_not_the_workflow(self):
        """The next run on GitHub stops at these records too, so waiting for one wouldn't help."""
        self.on_github("sync")
        records = self.records()
        for damaged in ({}, {**records, "workflow": None, "repos": None}):
            (self.root / "data/records.json").write_text(json.dumps(damaged))
            before = self.outputs()
            for command in ("sync", "build", "check", "today", "review"):
                with self.subTest(damaged=damaged, command=command):
                    message = self.cli(command, rc=2)
                    self.assertIn("There is no fixlog.json here.", message)
                    self.assertIn("data/records.json: ", message)
                    self.assertNotIn("let GitHub run it once", message)
            self.assertIn("data/records.json: ", self.on_github("sync", rc=2))
            self.assertEqual(self.outputs(), before)

    def test_a_missing_setting_is_named_even_if_the_records_are_damaged_too(self):
        """An edit of fixlog.json never reads the facts, so for one the records alone would be the wrong advice."""
        self.write_fixlog_json(user="octo", repositories=["octo/lamp"])
        self.cli("sync")
        self.write_fixlog_json(user="octo")
        edits = (("add", "octo/lamp#4"), ("exclude", "octo/lamp#4"))
        for command in edits:
            with self.subTest(command=command, records="usable"):
                message = self.cli(*command, rc=2)
                self.assertIn('fixlog.json has no "repositories".', message)
                self.assertNotIn("data/records.json", message)
        (self.root / "data/records.json").write_text("{}")
        for command in edits:
            with self.subTest(command=command, records="damaged"):
                message = self.cli(*command, rc=2)
                self.assertIn('fixlog.json has no "repositories".', message)
                self.assertIn("data/records.json: ", message)
        self.write_fixlog_json(user="octo", repositories=["octo/lamp"])
        self.cli("exclude", "octo/lamp#4")
        self.assertIn("data/records.json: ", self.cli("sync", rc=2))

    def test_settings_in_fixlog_json_alone_leave_no_trace_of_the_workflow(self):
        self.write_fixlog_json(user="octo", repositories=["octo/lamp"])
        self.cli("sync")
        from_computer = self.outputs()
        self.on_github("sync", handed_over="")
        self.assertEqual(self.outputs(), from_computer)
        self.assertNotIn("workflow", self.records())

    def test_a_log_can_move_back_to_settings_in_fixlog_json(self):
        self.on_github("sync")
        self.write_fixlog_json(user="octo", repositories=["octo/lamp"])
        self.workflow.unlink()
        self.cli("sync")
        self.assertNotIn("workflow", self.records())
        self.on_github("sync")
        self.workflow.write_text("jobs: {}\n")
        self.on_github("sync", handed_over="")
        self.assertNotIn("workflow", self.records())
        self.cli("check")

    def test_an_unknown_setting_is_named(self):
        self.assertIn('"month"', self.on_github("sync", rc=2, handed_over='{"month": "12"}'))

    def test_damaged_saved_values_are_refused(self):
        self.on_github("sync")
        records = self.records()
        for damage in (
            {"path": "../secret.yml"},
            {"fingerprint": "short"},
            {"owner": "Not a login"},
            {"values": []},
            {"values": {"month": "12"}},
            {"extra": 1},
        ):
            with self.subTest(damage=damage):
                damaged = {**records, "workflow": {**records["workflow"], **damage}}
                (self.root / "data/records.json").write_text(json.dumps(damaged))
                self.cli("check", rc=2)


if __name__ == "__main__":
    unittest.main()
