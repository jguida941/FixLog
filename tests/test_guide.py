"""What README.md, GUIDE.md and HOW-IT-WORKS.md ask people to paste has to work as printed, and their links have to lead somewhere."""

import json
import re
import shlex
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch

from fixlog.cli import COMMANDS, LOCK
from fixlog.charts import MOST_MONTHS, MOST_YEARS
from fixlog.model import CHANGE_STATES, CREDITED_RANK, validated_config
from fixlog.themes import COLOR_SETTINGS, COLOR_WORDS, LEAST_CONTRASTS, THEMES
from fixlog.workflow_settings import SETTING_PARSERS
from tests import test_cli as fixture
from tests.fake_github import FakeGitHub

ROOT = Path(__file__).resolve().parents[1]
DOCUMENTS = {
    name: (ROOT / name).read_text(encoding="utf-8")
    for name in ("README.md", "GUIDE.md", "HOW-IT-WORKS.md")
}
README, GUIDE, HOW_IT_WORKS = DOCUMENTS.values()


def code_blocks(language, markdown):
    """The code blocks in this language, without the indentation of the list they stand in."""
    return [
        textwrap.dedent(block)
        for block in re.findall(rf"(?ms)^ *```{language}\n(.*?)^ *```$", markdown)
    ]


def heading_anchors(markdown):
    """The anchors that GitHub gives to the headings."""
    text = re.sub(r"(?ms)^ *```.*?^ *```$", "", markdown)
    return {
        re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")
        for heading in re.findall(r"(?m)^#+ (.+)$", text)
    }


class Guide(unittest.TestCase):
    def setUp(self):
        [self.whole_workflow] = code_blocks("yaml", README)
        [self.every_setting, self.own_color, self.job_with_own_steps] = code_blocks("yaml", GUIDE)
        [self.settings_in_fixlog_json, self.whole_fixlog_json] = code_blocks("json", GUIDE)

    def test_the_workflow_is_one_short_file_that_only_calls_fixlog(self):
        self.assertLessEqual(len(self.whole_workflow.splitlines()), 20)
        self.assertIn("permissions:\n  contents: write\n", self.whole_workflow)
        self.assertRegex(
            self.whole_workflow,
            r"    uses: jguida941/fixlog/\.github/workflows/fixlog\.yml@[0-9a-f]{40}\n    with:\n",
        )
        self.assertNotIn("steps:", self.whole_workflow)

    def test_the_workflow_runs_after_a_changed_setting_but_not_after_its_own_commit(self):
        [paths] = re.findall(r"(?m)^    paths: \[(.+)\]$", self.whole_workflow)
        self.assertEqual(paths.split(", "), ["fixlog.json", ".github/workflows/fixlog.yml"])

    def test_the_example_shows_every_setting_with_a_value_that_works(self):
        shown_values = dict(re.findall(r"(?m)^  (\w+): (.+)$", self.every_setting))
        self.assertEqual(set(shown_values), set(SETTING_PARSERS) - set(COLOR_SETTINGS) | {"color"})
        validated_config(
            {
                "version": 1,
                "entries": [],
                "exclude": [],
                **{name: SETTING_PARSERS[name](text) for name, text in shown_values.items()},
            }
        )

    def test_a_setting_of_the_workflow_is_one_that_the_example_shows_too(self):
        [setting] = re.findall(r"(?m)^    with:\n  ( +\w+: .+)\n\Z", self.whole_workflow)
        self.assertIn(f"\n  {setting.strip()}\n", self.every_setting)

    def test_the_table_explains_every_setting(self):
        self.assertEqual(set(re.findall(r"(?m)^\| `(\w+)` \|", GUIDE)), set(SETTING_PARSERS))

    def test_the_guide_names_every_theme_and_the_limits_of_a_chart(self):
        [row] = re.findall(r"(?m)^\| `theme` \|.+$", GUIDE)
        [theme_input] = re.findall(
            r"(?m)^      theme:\n +description: (.+)$",
            (ROOT / ".github/workflows/fixlog.yml").read_text(encoding="utf-8"),
        )
        for name in THEMES:
            with self.subTest(theme=name):
                self.assertIn(f"`{name}`", row)
                self.assertIn(name, theme_input)
        self.assertIn(f"more than {MOST_MONTHS} months", GUIDE)
        self.assertIn(f"at most {MOST_YEARS} years", HOW_IT_WORKS)

    def test_the_part_about_colors_names_every_word_and_shows_colors_that_work(self):
        [part] = re.findall(r"(?ms)^### Colors of your own\n(.+?)^###? ", GUIDE)
        [words] = re.findall(r"(?m)^- \*\*By name:\*\* (.+?)\. ", part)
        self.assertEqual(re.findall(r"`(\w+)`", words), list(COLOR_WORDS))
        self.assertEqual(
            set(re.findall(r"(?m)^\| `(\w+)` \|", part)), set(COLOR_SETTINGS) - {"color"}
        )
        self.assertEqual(self.own_color, "with:\n  charts: true\n  color: purple\n")
        shown = re.findall(r'"?color"?: "?([^"`\n]+)', GUIDE)
        self.assertEqual(set(shown), {"purple", "#8250df", "#0a1f44, #ffd400"})
        for color in shown:
            with self.subTest(color=color):
                config = {"version": 1, "user": "octo", "repositories": []}
                validated_config({**config, "entries": [], "exclude": [], "color": color})
        for part_of_a_chart, least in (("the bars", LEAST_CONTRASTS["accent"]), ("text", 3)):
            self.assertIn(f"{least} to 1 for {part_of_a_chart}", HOW_IT_WORKS)
        self.assertEqual({LEAST_CONTRASTS["text"], LEAST_CONTRASTS["secondary_text"]}, {3})

    def test_a_job_with_own_steps_lets_the_action_commit(self):
        self.assertIn(
            "if: github.ref_name == github.event.repository.default_branch", self.job_with_own_steps
        )
        self.assertRegex(
            self.job_with_own_steps,
            r"uses: jguida941/fixlog@[0-9a-f]{40}\n +with:\n +commit: true\n",
        )

    def test_the_workflows_and_the_command_use_the_same_revision(self):
        revisions = re.findall(r"jguida941/fixlog\S*@([0-9a-f]{40})", "".join(DOCUMENTS.values()))
        self.assertEqual((len(revisions), len(set(revisions))), (3, 1))

    def test_links_to_a_file_lead_to_one(self):
        links = [
            (name, path)
            for name, text in DOCUMENTS.items()
            for path in re.findall(r"\]\((?![a-z]+:)([^)#\s]+)", text)
        ]
        self.assertGreater(len(links), 40)
        for name, path in links:
            with self.subTest(document=name, path=path):
                self.assertTrue((ROOT / path).is_file())

    def test_links_to_a_heading_lead_to_one(self):
        anchors = {name: heading_anchors(text) for name, text in DOCUMENTS.items()}
        links = [
            (linked_file or name, anchor)
            for name, text in DOCUMENTS.items()
            for linked_file, anchor in re.findall(r"\]\(([\w-]+\.md|)#([^)]+)\)", text)
        ]
        self.assertGreater(len(links), 60)
        for file, anchor in links:
            with self.subTest(file=file, anchor=anchor):
                self.assertIn(anchor, anchors[file])

    def test_the_example_table_has_the_columns_that_fixlog_writes(self):
        [columns] = re.findall(r"(?m)^\| Date \|.+\n\| --- .+\n", README)
        self.assertIn(columns, (ROOT / "tests/made_up_log/README.md").read_text(encoding="utf-8"))

    def test_the_label_table_has_every_label_that_the_readme_can_show(self):
        [table] = re.findall(r"(?ms)^\| Label \|.+?\n\n", HOW_IT_WORKS)
        self.assertEqual(
            set(re.findall(r"(?m)^\| \*\*(.+?)\*\* \|", table)),
            {state.label for state in CHANGE_STATES.values()}
            | {"Reverted", "In fork", "In another repository", "Partial contribution"}
            | {"Reported", "No attributable implementation"},
        )
        ranks = dict(re.findall(r"(?m)^\| \*\*(.+?)\*\* \|.* (\w+) \|$", table))
        for state in CHANGE_STATES.values():
            with self.subTest(label=state.label):
                self.assertEqual(int(ranks[state.label]), CREDITED_RANK - state.credit_rank + 1)

    def test_the_command_table_has_every_command(self):
        [table] = re.findall(r"(?ms)^\| Command \|.+?\n\n", HOW_IT_WORKS)
        self.assertEqual(set(re.findall(r"(?m)^\| `fixlog (\w+)` \|", table)), {"init", *COMMANDS})

    def test_the_messages_in_the_table_are_ones_that_fixlog_prints(self):
        [table] = re.findall(r"(?ms)^\| The message says \|.+?\n\n", GUIDE)
        messages = re.findall(r"`([^`]+)`", "".join(re.findall(r"(?m)^\|(.+?)\|", table)))
        self.assertGreater(len(messages), 10)
        sources = [*(ROOT / "fixlog").glob("*.py"), ROOT / "publish.sh"]
        printed_text = "".join(source.read_text(encoding="utf-8") for source in sources)
        for message in messages:
            if message == "is not defined in the referenced workflow":
                continue  # GitHub prints this one, before Fixlog starts.
            with self.subTest(message=message):
                self.assertIn(message.replace("HTTP 503", "HTTP {error.code}"), printed_text)


class GuideExamples(unittest.TestCase):
    """The guide's commands and its fixlog.json, tried in the order they stand there, with example/project on GitHub."""

    cli = fixture.Run.cli

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.github = github = FakeGitHub()
        for login in ("your-login", "example"):
            github.add_account(login)
        github.add_repository("your-login/tool")
        github.add_issue("your-login/tool", 1, by="your-login")
        github.merge_pull("your-login/tool", 2, by="your-login", body="Fixes #1")
        github.add_repository("example/project")
        for number in (42, 44):
            github.add_issue("example/project", number, by="example")
        for number in (12, 15, 51):
            github.merge_pull("example/project", number, by="your-login", body="")
        sha = github.add_commit("example/project", "your-login", "The commit that the guide names")
        commit = json.dumps(github.commits.pop(("example/project", sha)))
        github.commits["example/project", "a" * 40] = json.loads(commit.replace(sha, "a" * 40))
        github_patch = patch("fixlog.cli.GitHub", return_value=github)
        github_patch.start()
        self.addCleanup(github_patch.stop)
        blocks = re.findall(r"(?ms)^```(sh|json)\n(.*?)^```$", GUIDE + HOW_IT_WORKS)
        self.examples = [
            (language, text)
            for language, text in blocks
            if language == "json" or re.search(r"(?m)^fixlog ", text)
        ]

    def run_lines(self, block):
        for line in block.splitlines():
            if line == f"rm {LOCK}":
                (self.root / LOCK).unlink()
                continue
            output = self.cli(*shlex.split(line.removeprefix("fixlog ")))
            if line.startswith(("fixlog add", "fixlog exclude")):
                self.assertIn("Updated fixlog.json", output, line)

    def write_fixlog_json(self, content):
        """Save it with the settings that a workflow file would hand over."""
        settings = {"user": "your-login", "repositories": ["example/project"]}
        (self.root / "fixlog.json").write_text(json.dumps(settings | content))

    def test_a_log_starts_on_a_computer_with_the_settings_that_the_guide_shows(self):
        (_, settings), (_, first_commands) = self.examples[:2]
        self.run_lines(first_commands)
        self.assertEqual(json.loads((self.root / "fixlog.json").read_text()), json.loads(settings))
        self.assertIn("your-login/tool/issues/1", (self.root / "README.md").read_text())

    def test_one_line_in_a_new_fixlog_json_hides_an_entry_that_fixlog_found(self):
        self.github.merge_pull("example/project", 60, by="your-login", body="Fixes #42")
        self.write_fixlog_json({"version": 1, "entries": [], "exclude": []})
        self.cli("sync")
        self.assertIn("example/project/issues/42", (self.root / "README.md").read_text())
        [line] = re.findall(r"`(\{\"version\".+?\})`", GUIDE)
        self.write_fixlog_json(json.loads(line))
        self.cli("sync")
        self.assertNotIn("example/project/issues/42", (self.root / "README.md").read_text())

    def test_a_repository_that_was_made_again_can_be_taken_out_and_put_back(self):
        whole_account = {
            "version": 1,
            "entries": [],
            "exclude": [],
            "repositories": ["your-login/*"],
        }
        self.write_fixlog_json(whole_account)
        self.cli("sync")
        self.github.repositories["your-login/tool"]["id"] += 1000
        self.assertIn("Repository identity changed", self.cli("sync", rc=2))
        self.write_fixlog_json(whole_account | {"repositories": ["example/project"]})
        self.cli("sync")
        self.write_fixlog_json(whole_account)
        self.cli("sync")
        self.assertIn("your-login/tool/issues/1", (self.root / "README.md").read_text())

    def test_each_example_does_what_the_guide_says(self):
        self.write_fixlog_json({"version": 1, "entries": [], "exclude": []})
        counted_after_each_example = []
        for language, text in self.examples[2:]:
            if language == "json":
                self.write_fixlog_json(json.loads(text))
            else:
                if str(LOCK) in text:
                    (self.root / LOCK).touch()
                    self.assertIn("Another writer", self.cli("build", rc=2))
                self.run_lines(text)
            self.cli("sync")
            self.cli("check")
            records = json.loads((self.root / "data/records.json").read_text())
            counted_after_each_example.append(records["counted"])
        bug, change_without_issue = ["example/project#42"], ["example/project!12"]
        self.assertEqual(
            counted_after_each_example,
            [
                bug,  # add with --full
                [],  # add with --partial
                [],  # exclude
                [],  # exclude with --undo
                change_without_issue,
                bug,  # the whole fixlog.json, where the other change is reverted
                bug,  # add with --test
                [],  # add with --reference, for the commit that was the fix
                [],  # after an interrupted command
                [],  # today
            ],
        )


class ExampleOfOneBug(unittest.TestCase):
    """The bug that HOW-IT-WORKS.md follows from its report to the README, step by step."""

    cli = fixture.Run.cli
    write_fixlog_json = GuideExamples.write_fixlog_json

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.github = FakeGitHub()
        for login in ("your-login", "example"):
            self.github.add_account(login)
        self.github.add_repository("example/project")
        github_patch = patch("fixlog.cli.GitHub", return_value=self.github)
        github_patch.start()
        self.addCleanup(github_patch.stop)
        self.write_fixlog_json({"version": 1, "entries": [], "exclude": []})

    def rows(self):
        """The rows of the list in the README, as a reader sees them."""
        readme = (self.root / "README.md").read_text(encoding="utf-8")
        text = re.sub(r"\[((?:\\.|[^\]\\])+)\]\([^)]+\)", r"\1", readme).replace("\\#", "#")
        return re.findall(r"(?m)^\| \d.+$", text)

    def test_each_step_does_what_the_page_says(self):
        [row_in_the_page] = re.findall(r"(?m)^\| 2026.+$", HOW_IT_WORKS)
        bug, fix = "example/project#42", "example/project!51"

        self.github.add_issue("example/project", 42, by="example", at="2026-12-01T12:00:00Z")
        self.cli("sync")
        self.assertNotIn(bug, self.cli("review"))
        self.assertEqual(self.rows(), [])

        self.github.add_pull("example/project", 51, by="your-login", body="Fixes #42")
        self.cli("sync")
        self.assertRegex(self.cli("review"), f"{bug}.+{fix}")
        self.assertEqual(self.rows(), [])

        self.github.merge_pull(
            "example/project",
            51,
            by="your-login",
            body="Fixes #42",
            at="2026-12-16T12:00:00Z",
            merged_by="example",
        )
        self.assertIn("Added: https://github.com/example/project/issues/42", self.cli("sync"))
        [row] = self.rows()
        self.assertEqual(row.split(" | ")[0], row_in_the_page.split(" | ")[0])
        self.assertIn("**Merged**", (self.root / "README.md").read_text(encoding="utf-8"))
        records = json.loads((self.root / "data/records.json").read_text(encoding="utf-8"))
        proof = records["auto"][bug]
        self.assertEqual((proof["ref"], proof["bug_label"]), (fix, "bug"))
        self.assertTrue(proof["event_id"] and proof["revision"])
        self.assertTrue(records["repos"]["example/project"]["default_tip"])

        title = row_in_the_page.split(" | ")[2]
        self.cli("add", bug, "--title", title, "--test", "tests/test_conversion.py")
        self.cli("sync")
        self.assertEqual(self.rows(), [row_in_the_page])
        self.assertIn(
            f"/blob/{proof['revision']}/tests/test_conversion.py",
            (self.root / "README.md").read_text(encoding="utf-8"),
        )

        self.github.reopen_issue("example/project", 42, by="example", at="2026-12-20T12:00:00Z")
        self.assertIn("No longer counted", self.cli("sync"))
        [row] = self.rows()
        self.assertIn("No attributable implementation", row)

        self.write_fixlog_json({"version": 1, "entries": [], "exclude": []})
        self.cli("sync")
        self.assertEqual(self.rows(), [])


if __name__ == "__main__":
    unittest.main()
