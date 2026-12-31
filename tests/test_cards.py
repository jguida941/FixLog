"""With "layout": "cards" each fix has a picture of its own, which Fixlog keeps in data/ in light and dark."""

from html import unescape
import json
from pathlib import Path
import re
import tempfile
import unicodedata
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ElementTree

from fixlog.cards import Card, card_name
from fixlog.model import picture_colors, validated_config
from fixlog.render import MARK, cards, render
from fixlog.themes import THEMES
from tests import test_cli as fixture
from tests.fake_github import FakeGitHub

ROOT = Path(__file__).resolve().parents[1]
MADE_UP_LOG = ROOT / "tests/made_up_log"
SVG = "{http://www.w3.org/2000/svg}"
GITHUB = THEMES["github"]["light"]
LAMP, COMPASS, PROJECT = "made--up/lamp", "made--up/compass", "also--made-up/project"


class ShownCard:
    """What a reader sees in the file of a card."""

    def __init__(self, svg):
        self.root = ElementTree.fromstring(svg)
        self.lines = {}
        for element in self.root.iter(SVG + "text"):
            self.lines.setdefault(element.get("class"), []).append("".join(element.itertext()))
        self.title = self.lines["title"]
        [self.project], [self.date], [self.last] = [
            self.lines[kind] for kind in ("project", "date", "last")
        ]
        self.description = self.root.find(SVG + "title").text


def card_with(colors=GITHUB, **texts):
    usual_texts = {
        "issue_or_change": "octo/lamp#6",
        "project": "lamp",
        "date": "2026-12-06",
        "title": "The lamp stayed on",
        "last_line": "PR #16",
    }
    return ShownCard(Card(**{**usual_texts, **texts}).svg(colors))


class Drawing(unittest.TestCase):
    def test_a_card_shows_project_date_title_and_change(self):
        card = card_with()
        self.assertEqual(
            card.lines,
            {
                "project": ["lamp"],
                "date": ["Dec 6, 2026"],
                "title": ["The lamp stayed on"],
                "last": ["PR #16"],
            },
        )
        self.assertEqual(card.description, "lamp, Dec 6, 2026: The lamp stayed on (PR #16)")

    def test_a_longer_title_goes_on_two_lines_and_breaks_at_a_space(self):
        title = "A* could select a more expensive route at small coordinate scales"
        first, second = card_with(title=title).title
        self.assertEqual(f"{first} {second}", title)

    def test_a_title_that_does_not_fit_ends_with_three_dots_and_the_description_has_it_all(self):
        title = " ".join(["The lamp stayed on after a power cut"] * 6)
        card = card_with(title=title)
        first, second = card.title
        self.assertTrue(second.endswith("…"))
        self.assertTrue(title.startswith(f"{first} {second[:-1]}"))
        self.assertGreater(len(first) + len(second), 70)
        self.assertIn(f": {title} (", card.description)

    def test_a_line_ends_before_the_edge_and_uses_its_room(self):
        """The widths are those of semibold letters in the widest of the usual fonts, as a part of the font size."""
        edge = 400 - 18
        for letter, width in (
            ("W", 1.02),
            ("m", 0.98),
            ("&", 0.83),
            ("a", 0.6),
            ("i", 0.3),
            ("e", 0.6),
            ("語", 1),
            ("한", 1),
            ("😀", 1.37),
            # A letter with a vowel sign beside it, in Hindi and in Tamil.
            ("का", 1.09),
            ("கா", 1.51),
        ):
            with self.subTest(letter=letter):
                card = card_with(title=letter * 200, project=letter * 200, last_line=letter * 200)
                self.assertEqual(len(card.title), 2)
                for line, size, room in (
                    *((line, 15, edge) for line in card.title),
                    (card.last, 12, edge),
                    (card.project, 12, edge - 6.6 * 12),
                ):
                    self.assertLess(line.count(letter) * width * size, room)
                    self.assertGreater(line.count(letter) * width * size, 0.6 * room)
                for line in (card.title[1], card.project, card.last):
                    self.assertTrue(line.endswith(letter + "…"))

    def test_the_three_dots_have_room_too(self):
        """A Chinese character is as wide as the font is high, and three dots are never wider."""
        card = card_with(title="語" * 200, project="語" * 200, last_line="語" * 200)
        for line, size in ((card.title[1], 15), (card.last, 12)):
            self.assertLessEqual(len(line) * size, 400 - 2 * 18)

    def test_a_word_that_just_fits_stays_on_the_first_line(self):
        for length in range(60, 76):
            with self.subTest(length=length):
                word = "i" * length
                title = f"a {word} lampshade-warehouse"
                self.assertEqual(card_with(title=title).title, title.rsplit(" ", 1))

    def test_a_long_word_is_cut_only_where_the_line_ends(self):
        path = "/".join(["fixlog", "tests", "data"] * 20)
        first, second = card_with(title=path).title
        self.assertTrue(path.startswith(first + second.removesuffix("…")))
        self.assertGreater(len(first), 35)

    def test_what_a_reader_sees_as_one_letter_is_never_cut_in_two(self):
        for letter in ("e\u0301", "👍🏽", "🇩🇪", "❤\ufe0f"):
            for before in ("", "a", "ab", "abc"):
                with self.subTest(letter=ascii(letter), before=before):
                    title = before + letter * 100
                    first, second = card_with(title=title).title
                    for line in (first.removeprefix(before), second.removesuffix("…")):
                        self.assertEqual(line.replace(letter, ""), "")
                        self.assertTrue(line)

    def test_any_title_gives_a_file_that_can_be_read(self):
        for title in (
            '<script>alert("1")</script> & </text>',
            "]]> &amp; &#0; <!-- --",
            "not a letter: \ufffe\uffff",
            "مرحبا بالعالم",
            " ",
            "…",
        ):
            with self.subTest(title=ascii(title)):
                shown = re.sub("[\ufffe\uffff]", "\ufffd", title)
                card = card_with(title=title, project=title, last_line=title)
                self.assertEqual([card.title, card.project, card.last], [[shown], shown, shown])
                self.assertEqual(card.description, f"{shown}, Dec 6, 2026: {shown} ({shown})")

    def test_every_kind_of_letter_can_stand_in_a_title(self):
        """One of each category and width that Unicode has."""
        letters = {}
        for number in range(0x20, 0x110000):
            letter = chr(number)
            if letter.isprintable() or unicodedata.category(letter) == "Cn":
                kind = unicodedata.category(letter), unicodedata.east_asian_width(letter)
                letters.setdefault(kind, letter)
        self.assertGreater(len(letters), 40)
        for kind, letter in letters.items():
            with self.subTest(kind=kind, letter=ascii(letter)):
                self.assertLessEqual(len(card_with(title=f"A {letter * 300} b").title), 2)

    def test_the_colors_are_those_of_the_theme(self):
        for name, modes in THEMES.items():
            for mode, colors in modes.items():
                with self.subTest(theme=name, mode=mode):
                    svg = Card("octo/lamp#6", "lamp", "2026-12-06", "Title", "PR #16").svg(colors)
                    self.assertEqual(set(re.findall(r"#[0-9a-f]{6}\b", svg)), set(colors))

    def test_a_project_whose_color_is_too_pale_for_text_has_the_color_of_the_title(self):
        def project_color(accent):
            card = Card("octo/lamp#6", "lamp", "2026-12-06", "Title", "PR #16")
            svg = card.svg(GITHUB._replace(accent=accent))
            return re.search(r"\.project \{.*fill: (#\w+) \}", svg)[1]

        for accent in ("#8250df", "#0a1f44", "#949494"):
            self.assertEqual(project_color(accent), accent)
        for accent in ("#ffd400", "#959595", "#ffffff"):
            self.assertEqual(project_color(accent), GITHUB.text)

    def test_no_two_cards_share_a_name(self):
        names = [
            card_name(ref)
            for ref in (
                "octo/lamp#1",
                "octo/lamp!1",
                "octo/lamp#11",
                "octo/lamp.issue-1#1",
                "octo/lamp-issue-1#1",
                "octo-lamp/x#1",
                "octo/lamp-x#1",
                "octo/lamp.x#1",
                "octo/lamp_x#1",
                "octo/lamp@" + "1" * 40,
                "octo/lamp@" + "1" * 39 + "2",
            )
        ]
        self.assertEqual(len(set(names)), len(names))
        self.assertEqual(names[0], "card-octo.lamp.issue-1")
        for name in names:
            self.assertRegex(name, r"^card-[a-z0-9._-]+$")


class CardsInTheReadme(unittest.TestCase):
    def setUp(self):
        self.config = json.loads((MADE_UP_LOG / "fixlog.json").read_text(encoding="utf-8"))
        self.snapshot = json.loads((MADE_UP_LOG / "data/records.json").read_text(encoding="utf-8"))

    def readme(self, **settings):
        return render(validated_config({**self.config, **settings}), self.snapshot)

    def cards(self, **settings):
        """The shown cards by their issue or change."""
        config = validated_config({**self.config, "layout": "cards", **settings})
        return {
            card.issue_or_change: ShownCard(card.svg(GITHUB))
            for card in cards(config, self.snapshot)
        }

    def history(self, **settings):
        [_, history] = self.readme(layout="cards", **settings).split("## History\n\n")
        return history.split("\n\n<details>")[0].splitlines()

    def entry_titled(self, title):
        [entry] = [entry for entry in self.config["entries"] if entry["title"] == title]
        return entry

    def test_there_are_cards_only_if_the_layout_asks_for_them(self):
        for settings in ({}, {"layout": "table"}, {"layout": "list"}, {"charts": True}):
            with self.subTest(settings=settings):
                config = validated_config({**self.config, **settings})
                self.assertEqual(cards(config, self.snapshot), [])
                self.assertTrue("card-" not in self.readme(**settings))

    def test_every_row_of_the_table_has_a_card_that_opens_the_same_page(self):
        table = self.readme().split("| --- |\n")[1].split("\n\n")[0].splitlines()
        in_table = [
            re.match(r"\| (\S+) \| (\S+) \| \[(.+?)\]\((https://\S+?)\) \|", row).groups()
            for row in table
        ]
        lines, shown = self.history(), list(self.cards().values())
        self.assertEqual((len(lines), len(shown)), (18, 18))
        for (date, project, title, url), line, card in zip(in_table, lines, shown, strict=True):
            with self.subTest(title=title):
                self.assertTrue(line.startswith(f'<a href="{url}"><picture>'))
                self.assertTrue(line.endswith("</picture></a>"))
                self.assertEqual(card.project, project)
                self.assertEqual(" ".join(card.title), title.replace("\\", ""))
                year, _, day = date.split("‑")
                self.assertRegex(card.date, rf"^[A-Z][a-z][a-z] {int(day)}, {year}$")

    def test_a_card_in_the_readme_has_its_two_files_its_width_and_its_words(self):
        name = "data/card-made--up.lamp.issue-1"
        self.assertIn(
            f'<a href="https://github.com/{LAMP}/issues/1"><picture>'
            f'<source media="(prefers-color-scheme: dark)" srcset="{name}-dark.svg">'
            f'<img src="{name}-light.svg" width="408" alt="lamp, Mar 4, 2026: '
            'The lamp stayed on after a power cut (Commit 111111111 · Test linked)"></picture></a>',
            self.history(),
        )

    def test_the_rest_of_the_readme_stays_the_same(self):
        table, with_cards = self.readme(), self.readme(layout="cards")
        above_table, below_table = re.split(r"(?s)\| Date .+?(?=\n\n<details>)", table)
        above_cards, below_cards = re.split(r"(?s)<a href.+?(?=\n\n<details>)", with_cards)
        self.assertEqual(below_cards, below_table)
        self.assertEqual(
            above_cards,
            above_table.replace(
                "The table links problems, changes and tests where available.",
                "Each card opens its problem, and the notes below the cards link changes and tests "
                "where available.",
            ),
        )
        self.assertIn("### Monthly activity", below_cards)

    def test_the_last_line_names_the_change_or_says_what_is_missing(self):
        shown = {ref: card.last for ref, card in self.cards().items()}
        for ref, last_line in (
            (f"{LAMP}#1", "Commit 111111111 · Test linked"),
            (f"{LAMP}#2", "PR #3"),
            (f"{PROJECT}#10", "PR #11 · Test linked"),
            (f"{COMPASS}@{'a' * 40}", "Commit aaaaaaaaa"),
            (f"{PROJECT}#13", "Partial contribution"),
            (f"{LAMP}#43", "Reverted"),
            (f"{PROJECT}#42", "In another repository"),
            (f"{PROJECT}#41", "In fork"),
            (f"{COMPASS}#32", "Proposed"),
            (f"{COMPASS}#31", "Closed without merge"),
            (f"{PROJECT}#46", "No attributable implementation"),
            (f"{PROJECT}#45", "Reported"),
        ):
            with self.subTest(ref=ref):
                self.assertEqual(shown[ref], last_line)

    def test_two_changes_that_share_the_fix_are_counted(self):
        first, second = f"{PROJECT}!11", f"{PROJECT}!16"
        self.snapshot["items"][second]["date"] = self.snapshot["items"][first]["date"]
        entry = self.entry_titled("A page without a title stopped the build")
        entry["implementations"].append({"ref": second, "relation": "full"})
        self.assertEqual(self.cards()[f"{PROJECT}#10"].last, "PR #11 and 1 more · Test linked")
        entry["regression_tests"] = []
        self.assertEqual(self.cards()[f"{PROJECT}#10"].last, "PR #11 and 1 more")

    def test_the_cards_are_those_of_the_listed_months(self):
        listed = self.cards(months=2)
        self.assertEqual(
            {card.date.split()[0] for card in self.cards().values()}, {"Jan", "Feb", "Mar"}
        )
        self.assertEqual({card.date.split()[0] for card in listed.values()}, {"Feb", "Mar"})
        self.assertEqual(len(self.history(months=2)), len(listed))
        self.snapshot["checked"] = "2027-12-31"
        self.assertEqual(self.cards(months=1), {})
        self.assertTrue("<a href" not in self.readme(layout="cards", months=1))

    def test_a_log_without_an_entry_has_no_card(self):
        self.config["entries"] = []
        self.snapshot["auto"] = {}
        self.assertEqual(self.cards(), {})
        self.assertIn("No bugs listed yet.", self.readme(layout="cards"))

    def test_cards_and_charts_do_not_depend_on_each_other(self):
        """Four READMEs: with neither, with one of them and with both."""
        with_neither, with_charts = self.readme(), self.readme(charts=True)
        with_cards, with_both = self.readme(layout="cards"), self.readme(
            layout="cards", charts=True
        )
        charts = re.findall(r"(?m)^<picture>.+\n", with_charts)
        self.assertEqual(len(charts), 2)
        self.assertEqual(re.findall(r"(?m)^<picture>.+\n", with_both), charts)
        self.assertEqual(
            re.findall(r"(?m)^<a href.+\n", with_both), [f"{x}\n" for x in self.history()]
        )
        without_charts, activity, _ = with_cards.partition("\n### Monthly activity\n")
        self.assertTrue(activity)
        self.assertEqual(with_both.replace("".join(charts) + "\n", ""), without_charts)
        self.assertTrue("<picture>" not in with_neither)

    def test_a_title_from_github_is_shown_only_if_the_settings_ask_for_it(self):
        self.snapshot["auto"][f"{LAMP}#4"]["title"] = 'A "title" <b>by</b> somebody & else'
        self.assertEqual(self.cards()[f"{LAMP}#4"].title, ["Public issue #4"])
        shown = self.cards(issue_titles=True)[f"{LAMP}#4"]
        self.assertEqual(shown.title, ['A "title" <b>by</b> somebody & else'])
        [line] = [
            line
            for line in self.history(issue_titles=True)
            if "card-made--up.lamp.issue-4-" in line
        ]
        [alt] = re.findall(r'alt="([^"<>]*)"></picture></a>$', line)
        self.assertEqual(unescape(alt), shown.description)

    def test_the_same_records_give_the_same_cards(self):
        config = validated_config({**self.config, "layout": "cards"})
        colors = picture_colors(config)["dark"]
        first, second = [
            [card.svg(colors) for card in cards(config, self.snapshot)] for _ in range(2)
        ]
        self.assertEqual(first, second)


class CardFiles(unittest.TestCase):
    cli = fixture.Run.cli
    outputs = fixture.Run.outputs

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.github = FakeGitHub()
        self.github.add_account("octo")
        self.github.add_repository("octo/lamp")
        self.fix(4)
        github_patch = patch("fixlog.cli.GitHub", return_value=self.github)
        github_patch.start()
        self.addCleanup(github_patch.stop)

    def fix(self, number):
        self.github.add_issue("octo/lamp", number, by="octo")
        self.github.add_commit("octo/lamp", "octo", f"Fixes #{number}")

    def save_settings(self, **settings):
        config = {
            "version": 1,
            "user": "octo",
            "repositories": ["octo/*"],
            "entries": [],
            "exclude": [],
        }
        (self.root / "fixlog.json").write_text(json.dumps(config | settings))

    def card_files(self, *numbers):
        return {
            Path("data", f"card-octo.lamp.issue-{number}-{mode}.svg")
            for number in numbers
            for mode in ("light", "dark")
        }

    def pictures(self):
        return {path.relative_to(self.root) for path in (self.root / "data").glob("*.svg")}

    def assert_pictures(self, expected):
        """These are the pictures in the log, and the README shows each of them."""
        self.assertEqual(self.pictures(), expected)
        readme = (self.root / "README.md").read_text()
        self.assertEqual(set(map(Path, re.findall(r'(?:src|srcset)="([^"]+)"', readme))), expected)
        for path in expected:
            self.assertTrue((self.root / path).read_text().startswith(f"{MARK}\n<svg "))
        self.cli("check")

    def test_a_new_fix_brings_its_card_and_a_hidden_one_takes_it_along(self):
        self.save_settings(layout="cards")
        self.cli("sync")
        self.assert_pictures(self.card_files(4))
        self.fix(5)
        self.cli("sync")
        self.assert_pictures(self.card_files(4, 5))
        self.save_settings(layout="cards", exclude=["octo/lamp#4"])
        self.cli("sync")
        self.assert_pictures(self.card_files(5))

    def test_the_cards_come_and_go_with_the_layout(self):
        charts = {Path("data", f"fixes-over-time-{mode}.svg") for mode in ("light", "dark")}
        self.save_settings()
        self.cli("sync")
        table = self.outputs()
        for settings, pictures in (
            ({"layout": "cards"}, self.card_files(4)),
            ({"layout": "cards", "charts": True}, self.card_files(4) | charts),
            ({"layout": "list", "charts": True}, charts),
            ({"layout": "cards"}, self.card_files(4)),
            ({"layout": "list"}, set()),
            ({"layout": "cards"}, self.card_files(4)),
            ({}, set()),
        ):
            with self.subTest(settings=settings):
                self.save_settings(**settings)
                self.assertIn("run fixlog build", self.cli("check", rc=2))
                self.cli("build")
                self.assert_pictures(pictures)
        self.assertEqual(self.outputs(), table)

    def test_an_edited_or_deleted_card_is_written_again(self):
        self.save_settings(layout="cards")
        self.cli("sync")
        path = self.root / "data/card-octo.lamp.issue-4-dark.svg"
        content = path.read_text()
        for change in ("edit", "delete"):
            with self.subTest(change=change):
                if change == "delete":
                    path.unlink()
                else:
                    path.write_text(content.replace("Public issue", "Private issue"))
                self.assertIn("run fixlog build", self.cli("check", rc=2))
                self.cli("sync", "--changes-only")
                self.assertEqual(path.read_text(), content)

    def test_another_color_changes_the_cards_and_not_the_readme(self):
        self.save_settings(layout="cards")
        self.cli("sync")
        before = self.outputs()
        self.save_settings(layout="cards", color="#8250df, #a371f7")
        self.cli("build")
        self.assertEqual(self.outputs(), before)
        for mode, color in (("light", "#8250df"), ("dark", "#a371f7")):
            svg = (self.root / f"data/card-octo.lamp.issue-4-{mode}.svg").read_text()
            self.assertIn(f"font-weight: 600; fill: {color} }}", svg)
            self.assertNotIn(THEMES["github"][mode].accent, svg)

    def test_pictures_of_your_own_stay(self):
        own = {
            self.root / "data" / name: f"{name} is mine"
            for name in (
                "card-business-light.svg",
                "card-octo.lamp.issue-9-dark.svg",
                "card-octo.lamp.issue-4.svg",
                "card.svg",
            )
        }
        (self.root / "data").mkdir()
        for path, content in own.items():
            path.write_text(content)
        (self.root / "data/card-folder-light.svg").mkdir()
        for settings in ({"layout": "cards"}, {}):
            self.save_settings(**settings)
            self.cli("sync")
            self.cli("check")
            self.assertEqual({path: path.read_text() for path in own}, own)

    def test_a_file_of_your_own_with_the_name_of_a_card_is_never_replaced(self):
        name = "data/card-octo.lamp.issue-4-dark.svg"
        self.save_settings()
        self.cli("sync")
        before = self.outputs()
        (self.root / name).write_text("mine")
        self.save_settings(layout="cards")
        for command in ("sync", "build"):
            self.assertIn(f"non-generated {name}", self.cli(command, rc=2))
        self.assertEqual((self.root / name).read_text(), "mine")
        self.assertEqual(self.outputs(), before)
        self.assertEqual(self.pictures(), {Path(name)})

    def test_a_symbolic_link_is_neither_followed_nor_deleted(self):
        generated = f"{MARK}\n<svg/>\n"
        elsewhere = self.root / "elsewhere.svg"
        elsewhere.write_text(generated)
        (self.root / "data").mkdir()
        link = self.root / "data/card-octo.lamp.issue-4-light.svg"
        for target in (elsewhere, self.root / "missing.svg"):
            with self.subTest(target=target.name):
                link.symlink_to(target)
                self.save_settings()
                self.cli("sync")
                self.assertTrue(link.is_symlink())
                self.save_settings(layout="cards")
                self.assertIn("card-octo.lamp.issue-4-light.svg", self.cli("sync", rc=2))
                self.assertTrue(link.is_symlink())
                self.assertEqual(elsewhere.read_text(), generated)
                self.assertFalse((self.root / "missing.svg").exists())
                link.unlink()


if __name__ == "__main__":
    unittest.main()
