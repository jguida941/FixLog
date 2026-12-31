"""With "layout": "list" the README gives each entry three short lines instead of a table row.

The tests for "layout": "cards" are in test_cards.py.
"""

import json
from pathlib import Path
import re
import unittest

from fixlog.model import Problem, picture_colors, validated_config
from fixlog.pictures import picture_files
from fixlog.render import MARK, cards, render

ROOT = Path(__file__).resolve().parents[1]
MADE_UP_LOG, GUIDE = ROOT / "tests/made_up_log", ROOT / "GUIDE.md"
CARD_IN_GUIDE = ROOT / "examples/card"
LAMP, COMPASS, PROJECT = [
    f"https://github.com/{name}"
    for name in ("made--up/lamp", "made--up/compass", "also--made-up/project")
]


class Layout(unittest.TestCase):
    def setUp(self):
        self.config = json.loads((MADE_UP_LOG / "fixlog.json").read_text(encoding="utf-8"))
        self.snapshot = json.loads((MADE_UP_LOG / "data/records.json").read_text(encoding="utf-8"))

    def readme(self, **settings):
        return render(validated_config({**self.config, **settings}), self.snapshot)

    def listed_entries(self, **settings):
        history = self.readme(layout="list", **settings).split("## History\n\n")[1]
        return history.split("\n\n<details>")[0].split("\n\n")

    def whole_list(self):
        return "\n\n".join(self.listed_entries())

    def entry_titled(self, title):
        [entry] = [entry for entry in self.config["entries"] if entry["title"] == title]
        return entry

    def test_a_table_stays_what_it_was_unless_a_list_is_asked_for(self):
        table = (MADE_UP_LOG / "README.md").read_text(encoding="utf-8")
        self.assertEqual(self.readme(), table)
        self.assertEqual(self.readme(layout="table"), table)

    def test_an_entry_has_its_project_and_date_its_problem_and_its_links(self):
        change = "5" * 40
        self.assertIn(
            "**also--made-up/project** · Jan 31, 2026<br>"
            "A page without a title stopped the build<br>"
            f"[Issue #10]({PROJECT}/issues/10) · [PR #11]({PROJECT}/pull/11) · "
            f"[Test]({PROJECT}/blob/{change}/tests/test_titles.py#L5-L9)",
            self.listed_entries(),
        )

    def test_an_own_project_goes_without_its_owner_and_every_test_has_a_link(self):
        change = "1" * 40
        self.assertIn(
            "**lamp** · Mar 4, 2026<br>"
            "The lamp stayed on after a power cut<br>"
            f"[Issue #1]({LAMP}/issues/1) · [Commit 111111111]({LAMP}/commit/{change}) · "
            f"[Test]({LAMP}/blob/{change}/tests/test%20power%20%5Bold%5D.py) · "
            f"[Test 2]({LAMP}/blob/{change}/tests/test_power.py#L10-L20)",
            self.listed_entries(),
        )

    def test_an_entry_without_an_issue_links_its_change_once(self):
        self.assertIn(
            "**compass** · Feb 20, 2026<br>North and south were swapped<br>"
            f"[Commit aaaaaaaaa]({COMPASS}/commit/{'a' * 40})",
            self.listed_entries(),
        )

    def test_an_entry_without_a_finished_fix_says_its_state(self):
        entries = self.listed_entries()
        for title, issue, state in (
            ("The timer ran backwards", f"[Issue #43]({LAMP}/issues/43)", "Reverted"),
            ("The dial was drawn twice", f"[Issue #32]({COMPASS}/issues/32)", "Proposed"),
            (
                "Long file names were cut",
                f"[Issue #13]({PROJECT}/issues/13)",
                "Partial contribution",
            ),
            ("Search found nothing in long pages", f"[Issue #45]({PROJECT}/issues/45)", "Reported"),
        ):
            with self.subTest(state=state):
                [entry] = [entry for entry in entries if f"<br>{title}<br>" in entry]
                self.assertTrue(entry.endswith(f"<br>{title}<br>{issue} · {state}"), entry)

    def test_the_date_names_its_month(self):
        names = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
        for month, name in enumerate(names, 1):
            with self.subTest(month=month):
                self.snapshot["items"]["made--up/compass!22"]["date"] = f"2025-{month:02}-09"
                self.assertIn(f"**compass** · {name} 9, 2025<br>The dial was", self.whole_list())

    def test_the_name_of_a_project_stays_plain_text(self):
        for repository, shown in (
            ("made--up/_lamp_", r"\_lamp\_"),
            ("ex-ample/la_mp", r"ex-ample/la\_mp"),
        ):
            with self.subTest(repository=repository):
                self.setUp()
                self.config, self.snapshot = json.loads(
                    json.dumps([self.config, self.snapshot]).replace(
                        "also--made-up/project", repository
                    )
                )
                self.assertIn(f"**{shown}** · Jan 31, 2026<br>", self.whole_list())
                self.assertIn(f"| 2026‑01‑31 | {shown} |", self.readme())

    def test_two_changes_that_share_the_fix_are_both_linked(self):
        first, second = "also--made-up/project!11", "also--made-up/project!16"
        self.snapshot["items"][second]["date"] = self.snapshot["items"][first]["date"]
        entry = self.entry_titled("A page without a title stopped the build")
        entry["implementations"].append({"ref": second, "relation": "full"})
        entry["regression_tests"] = []
        self.assertIn(
            f"<br>[Issue #10]({PROJECT}/issues/10) · [PR #11]({PROJECT}/pull/11) · "
            f"[PR #16]({PROJECT}/pull/16)",
            self.whole_list(),
        )

    def test_a_pull_request_and_a_commit_of_the_same_day_are_both_linked_with_their_tests(self):
        pull, commit = "also--made-up/project!11", "also--made-up/project@" + "e" * 40
        pull_date = self.snapshot["items"][pull]["date"]
        entry = self.entry_titled("A page without a title stopped the build")
        [pull_test] = entry["regression_tests"]
        entry["implementations"].append({"ref": commit, "relation": "full"})
        entry["regression_tests"].append(
            {"implementation": commit, "path": "tests/test_pages.py", "revision": "e" * 40}
        )
        self.assertEqual((pull_test["implementation"], pull_date), (pull, "2026-01-31"))
        pull_link = f"[PR #11]({PROJECT}/pull/11)"
        pull_test_url = f"{PROJECT}/blob/{'5' * 40}/tests/test_titles.py#L5-L9"
        commit_url = f"{PROJECT}/commit/{'e' * 40}"
        commit_test_url = f"{PROJECT}/blob/{'e' * 40}/tests/test_pages.py"
        for commit_date, fixes_in_table, tests_in_table, links_in_list in (
            (
                "2026-01-30",
                pull_link,
                f"[test]({pull_test_url})",
                f"{pull_link} · [Test]({pull_test_url})",
            ),
            (
                pull_date,
                f"{pull_link}, [eeeeeeeee]({commit_url})",
                f"[test]({pull_test_url}), [test 2]({commit_test_url})",
                f"{pull_link} · [Commit eeeeeeeee]({commit_url}) · "
                f"[Test]({pull_test_url}) · [Test 2]({commit_test_url})",
            ),
            (
                "2026-02-01",
                f"[eeeeeeeee]({commit_url})",
                f"[test]({commit_test_url})",
                f"[Commit eeeeeeeee]({commit_url}) · [Test]({commit_test_url})",
            ),
        ):
            with self.subTest(commit_date=commit_date):
                self.snapshot["items"][commit] = {
                    **self.snapshot["items"][pull],
                    "state": "default",
                    "date": commit_date,
                    "sha": "e" * 40,
                }
                self.assertIn(f" | {fixes_in_table} | {tests_in_table} |\n", self.readme())
                self.assertIn(
                    f"<br>[Issue #10]({PROJECT}/issues/10) · {links_in_list}", self.whole_list()
                )

    def test_the_list_has_the_entries_of_the_table_in_the_same_order(self):
        issue_or_change_url = r"\(https://github\.com/([\w/-]+(?:issues|commit)/\w+)\)"
        table_rows = self.readme().split("| --- |\n")[1].split("\n\n")[0].splitlines()
        in_table = [re.search(issue_or_change_url, row)[1] for row in table_rows]
        in_list = [re.search(issue_or_change_url, entry)[1] for entry in self.listed_entries()]
        self.assertEqual(in_list, in_table)
        self.assertEqual(len(in_list), 18)

    def test_the_rest_of_the_readme_stays_the_same(self):
        above_table, below_table = re.split(r"(?s)\| Date .+?(?=\n\n<details>)", self.readme())
        above_list, below_list = re.split(
            r"(?s)(?<=## History\n\n).+?(?=\n\n<details>)", self.readme(layout="list")
        )
        self.assertEqual(below_list, below_table)
        self.assertIn(". The table links problems, changes and tests ", above_table)
        self.assertEqual(above_list, above_table.replace("The table links", "The list links"))

    def test_a_typed_title_stays_plain_text_on_its_own_line(self):
        entry = self.entry_titled("The dial was drawn twice")
        for title, shown in (
            ("# 1. *Not* a heading", r"\# 1. \*Not\* a heading"),
            ("- <b>a|b</b> [c](d)", r"- &lt;b&gt;a\|b&lt;/b&gt; \[c\](d)"),
        ):
            with self.subTest(title=title):
                entry["title"] = title
                self.assertIn(
                    f"**compass** · Jan 12, 2026<br>{shown}<br>"
                    f"[Issue #32]({COMPASS}/issues/32) · Proposed",
                    self.listed_entries(),
                )

    def test_a_title_from_github_links_its_issue(self):
        self.snapshot["auto"]["made--up/lamp#4"]["title"] = "See www.example.com for $x$"
        self.assertIn(
            "**lamp** · Feb 11, 2026<br>"
            f"[See www.example.com for $x$]({LAMP}/issues/4)<br>"
            f"[Issue #4]({LAMP}/issues/4) · [PR #5]({LAMP}/pull/5)",
            self.listed_entries(issue_titles=True),
        )
        self.assertNotIn("example.com", self.readme(layout="list"))

    def use_the_fix_that_the_guide_shows(self):
        repository = "jguida941/dijkstra-dashboard"
        issue, pull = f"{repository}#6", f"{repository}!16"
        merge_commit = "c9d1b4b1716781076e5abb51271a5fe4b579dd98"
        self.config |= {
            "user": "jguida941",
            "repositories": [repository],
            "exclude": [],
            "entries": [
                {
                    "title": "A* could select a more expensive route at small coordinate scales",
                    "issue": issue,
                    "implementations": [{"ref": pull, "relation": "full"}],
                    "regression_tests": [
                        {
                            "implementation": pull,
                            "revision": merge_commit,
                            "path": "tests/core/test_astar_order.py",
                            "lines": [27, 44],
                        }
                    ],
                }
            ],
        }
        facts = {"author_id": 1, "own": True, "date": "2026-12-16"}
        self.snapshot |= {
            "auto": {},
            "repos": {repository: {"id": 1, "fork": False, "default_tip": merge_commit}},
            "items": {
                issue: {**facts, "state": "closed"},
                pull: {**facts, "state": "merged-default", "sha": merge_commit},
            },
        }

    def test_the_guide_shows_one_fix_in_every_layout_the_way_fixlog_writes_it(self):
        self.use_the_fix_that_the_guide_shows()
        guide = GUIDE.read_text(encoding="utf-8")
        [section] = re.findall(r"(?ms)^### More about `layout`\n(.+?)^### ", guide)
        [table] = re.findall(r"(?ms)^\*\*`layout: table`\*\*.+?\n\n(\|.+?)\n\n", section)
        [entry] = re.findall(r"(?ms)^\*\*`layout: list`\*\*.+?\n\n> (.+?)\n\n", section)
        self.assertIn(f"## History\n\n{table}\n\n<details>", self.readme(layout="table"))
        self.assertEqual([entry], self.listed_entries())
        self.assertIn(table.splitlines()[-1], (ROOT / "README.md").read_text(encoding="utf-8"))
        [shown_card] = re.findall(r"(?ms)^\*\*`layout: cards`\*\*.+?\n\n(<a .+?)\n\n", section)
        self.assertIn(
            f"## History\n\n{shown_card.replace('examples/card/', 'data/')}\n\n<details>",
            self.readme(layout="cards"),
        )
        config = validated_config({**self.config, "layout": "cards"})
        [card] = cards(config, self.snapshot)
        self.assertEqual(
            {f"data/{path.name}": path.read_text("utf-8") for path in CARD_IN_GUIDE.iterdir()},
            {
                path.as_posix(): f"{MARK}\n{svg}"
                for path, svg in picture_files(card, picture_colors(config)).items()
            },
        )

    def test_another_layout_is_refused(self):
        for value in ("grid", "List", "card", "", "table ", None, True, ["list"], {}):
            with self.subTest(value=value):
                with self.assertRaisesRegex(
                    Problem, '^The "layout" must be "table", "list" or "cards".$'
                ):
                    self.readme(layout=value)


if __name__ == "__main__":
    unittest.main()
