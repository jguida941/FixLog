"""With "layout": "cards" each fix has a picture of its own with buttons at its bottom edge, in light and dark."""

from html import unescape
import json
from pathlib import Path
import re
import tempfile
import unicodedata
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ElementTree

from fixlog.cards import Card, card_files, card_name
from fixlog.model import picture_colors, validated_config
from fixlog.render import MARK, cards, render
from fixlog.themes import THEMES, card_colors
from tests import test_charts, test_cli as fixture
from tests.fake_github import FakeGitHub

ROOT = Path(__file__).resolve().parents[1]
MADE_UP_LOG = ROOT / "tests/made_up_log"
SVG = "{http://www.w3.org/2000/svg}"
GITHUB = THEMES["github"]["light"]
GAP = Path("data/card-gap.svg")
LAMP, COMPASS, PROJECT = "made--up/lamp", "made--up/compass", "also--made-up/project"


class ShownCard:
    """What a reader sees in the file of a card. It has a state only if it has no buttons."""

    def __init__(self, svg):
        self.root = ElementTree.fromstring(svg)
        self.lines = {}
        for element in self.root.iter(SVG + "text"):
            self.lines.setdefault(element.get("class"), []).append("".join(element.itertext()))
        self.title = self.lines["title"]
        [self.project], [self.date] = self.lines["project"], self.lines["date"]
        [self.state] = self.lines.get("state", [None])
        self.description = self.root.find(SVG + "title").text


def card_with(*labels, **texts):
    """A card with these buttons."""
    usual_texts = {
        "issue_or_change": "octo/lamp#6",
        "project": "lamp",
        "date": "2026-12-06",
        "title": "The lamp stayed on",
        "state": "Proposed",
    }
    links = tuple((label, f"https://example.com/{label}") for label in labels)
    return Card(**{**usual_texts, **texts}, links=links)


def shown(card):
    return ShownCard(card.svg(GITHUB))


class Drawing(unittest.TestCase):
    def test_a_card_shows_project_date_and_title_and_without_a_button_what_is_missing(self):
        always = {
            "project": ["lamp"],
            "date": ["Dec 6, 2026"],
            "title": ["The lamp stayed on"],
        }
        card = shown(card_with("PR #16"))
        self.assertEqual(card.lines, always)
        self.assertEqual(card.description, "lamp, Dec 6, 2026: The lamp stayed on")
        card = shown(card_with())
        self.assertEqual(card.lines, {**always, "state": ["Proposed"]})
        self.assertEqual(card.description, "lamp, Dec 6, 2026: The lamp stayed on (Proposed)")

    def test_a_longer_title_goes_on_two_lines_and_breaks_at_a_space(self):
        title = "A* could select a more expensive route at small coordinate scales"
        first, second = shown(card_with(title=title)).title
        self.assertEqual(f"{first} {second}", title)

    def test_a_title_that_does_not_fit_ends_with_three_dots_and_the_description_has_it_all(self):
        title = " ".join(["The lamp stayed on after a power cut"] * 6)
        card = shown(card_with(title=title))
        first, second = card.title
        self.assertTrue(second.endswith("…"))
        self.assertTrue(title.startswith(f"{first} {second[:-1]}"))
        self.assertGreater(len(first) + len(second), 70)
        self.assertIn(f": {title} (", card.description)

    def test_a_line_ends_before_the_edge_and_uses_its_room(self):
        """The widths are those of semibold letters in the widest of the usual fonts, as a part of the font size."""
        edge = 390 - 14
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
                card = shown(
                    card_with(title=letter * 200, project=letter * 200, state=letter * 200)
                )
                self.assertEqual(len(card.title), 2)
                for line, size, room in (
                    *((line, 15, edge) for line in card.title),
                    (card.state, 12, edge),
                    (card.project, 12, edge - 6.6 * 12),
                ):
                    self.assertLess(line.count(letter) * width * size, room)
                    self.assertGreater(line.count(letter) * width * size, 0.6 * room)
                for line in (card.title[1], card.project, card.state):
                    self.assertTrue(line.endswith(letter + "…"))

    def test_the_three_dots_have_room_too(self):
        """A Chinese character is as wide as the font is high, and three dots are never wider."""
        card = shown(card_with(title="語" * 200, project="語" * 200, state="語" * 200))
        for line, size in ((card.title[1], 15), (card.state, 12)):
            self.assertLessEqual(len(line) * size, 390 - 2 * 14)

    def test_a_word_that_just_fits_stays_on_the_first_line(self):
        for length in range(60, 75):
            with self.subTest(length=length):
                word = "i" * length
                title = f"a {word} lampshade-warehouse"
                self.assertEqual(shown(card_with(title=title)).title, title.rsplit(" ", 1))

    def test_a_long_word_is_cut_only_where_the_line_ends(self):
        path = "/".join(["fixlog", "tests", "data"] * 20)
        first, second = shown(card_with(title=path)).title
        self.assertTrue(path.startswith(first + second.removesuffix("…")))
        self.assertGreater(len(first), 35)

    def test_what_a_reader_sees_as_one_letter_is_never_cut_in_two(self):
        for letter in ("e\u0301", "👍🏽", "🇩🇪", "❤\ufe0f"):
            for before in ("", "a", "ab", "abc"):
                with self.subTest(letter=ascii(letter), before=before):
                    title = before + letter * 100
                    first, second = shown(card_with(title=title)).title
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
                words = re.sub("[\ufffe\uffff]", "\ufffd", title)
                card = shown(card_with(title=title, project=title, state=title))
                self.assertEqual([card.title, card.project, card.state], [[words], words, words])
                self.assertEqual(card.description, f"{words}, Dec 6, 2026: {words} ({words})")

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
                card = shown(card_with(title=f"A {letter * 300} b"))
                self.assertLessEqual(len(card.title), 2)

    def test_the_colors_are_those_of_the_theme_on_the_background_of_the_box(self):
        """Nothing is drawn behind the words, so the box of GitHub around the pictures shows through."""
        contrast = test_charts.Themes().contrast
        for name, modes in THEMES.items():
            for mode, colors in card_colors(modes).items():
                with self.subTest(theme=name, mode=mode):
                    box = {"light": "#f6f8fa", "dark": "#151b23"}[mode]
                    self.assertEqual(colors, modes[mode]._replace(background=box))
                    for text_color in (colors.text, colors.secondary_text, colors.accent):
                        self.assertGreaterEqual(contrast(text_color, box), 4.5)
                    card = card_with("PR #16", "Test")
                    pictures = [card, card_with(), *card.button_rows[0]]
                    svg = "".join(picture.svg(colors) for picture in pictures)
                    self.assertEqual(set(re.findall(r"#[0-9a-f]{6}\b", svg)), set(colors) - {box})
                    self.assertTrue("<rect" not in svg)
                    self.assertTrue("prefers-color-scheme" not in svg)

    def test_words_that_the_box_would_hide_have_another_color(self):
        def colors_in_light(**own_colors):
            return card_colors({**THEMES["github"], "light": GITHUB._replace(**own_colors)})[
                "light"
            ]

        for accent in ("#8250df", "#0a1f44", "#8f8f8f"):
            self.assertEqual(colors_in_light(accent=accent).accent, accent)
        for accent in ("#ffd400", "#909090", "#ffffff"):
            self.assertEqual(colors_in_light(accent=accent).accent, GITHUB.text)
        white_on_black = {"background": "#000000", "text": "#ffffff", "secondary_text": "#dddddd"}
        colors = colors_in_light(**white_on_black, accent="#ffd400")
        self.assertEqual(
            (colors.text, colors.secondary_text, colors.accent),
            (GITHUB.text, GITHUB.secondary_text, GITHUB.text),
        )

    def test_there_are_at_most_three_buttons_in_a_row(self):
        for count, expected in enumerate(
            ([], [1], [2], [3], [2, 2], [2, 3], [3, 3], [2, 2, 3]),
        ):
            with self.subTest(count=count):
                card = card_with(*(f"Test {number}" for number in range(count)))
                self.assertEqual([len(row) for row in card.button_rows], expected)
                buttons = [button for row in card.button_rows for button in row]
                self.assertEqual(
                    tuple((button.label, button.url) for button in buttons), card.links
                )
                self.assertEqual(
                    [(button.place, button.buttons_in_row) for button in buttons],
                    [(place, length) for length in expected for place in range(1, length + 1)],
                )

    def test_the_line_above_the_buttons_goes_from_margin_to_margin_without_a_gap(self):
        for labels in (["PR #16"], ["PR #16", "Test"], ["Commit 111111111", "Test", "Test 2"]):
            with self.subTest(labels=labels):
                [row] = card_with(*labels).button_rows
                lines, left_edge = [], 0
                for button, label in zip(row, labels, strict=True):
                    svg = button.svg(GITHUB)
                    width = float(re.search(r'viewBox="0 0 (\S+) 30"', svg)[1])
                    start, end = map(float, re.search(r'd="M(\S+) 0.5H([\d.]+)"', svg).groups())
                    self.assertIn(f'<text class="button" x="{(start + end) / 2:.1f}"', svg)
                    self.assertIn(f">{label}</text>", svg)
                    self.assertEqual("V25" in svg, button is not row[0])
                    lines.append((left_edge + start, left_edge + end))
                    left_edge += width
                self.assertEqual(left_edge, 390)
                self.assertEqual((lines[0][0], lines[-1][1]), (14, 390 - 14))
                for (_, end), (next_start, _) in zip(lines, lines[1:]):
                    self.assertEqual(end, next_start)

    def test_a_browser_that_rounds_a_height_does_not_make_a_picture_narrower(self):
        """By itself, an SVG picture shrinks as a whole in a place that is a pixel too low for it."""
        card = card_with("PR #16", "Test")
        for picture in (card, card_with(), *card.button_rows[0]):
            self.assertIn(' preserveAspectRatio="none" ', picture.svg(GITHUB))

    def test_buttons_do_not_make_the_box_wider(self):
        """GitHub's box is as wide as its widest row of pictures in their own size, whatever width the README says."""
        for labels in (["PR #16"], ["PR #16", "Test"], ["PR #16", "Test", "Test 2"]):
            [row] = card_with(*labels).button_rows
            own_widths = [
                float(re.search(r' width="(\S+)"', button.svg(GITHUB))[1]) for button in row
            ]
            self.assertLess(sum(own_widths), 390)

    def test_a_card_without_a_button_is_as_high_as_one_with_a_row_of_them(self):
        def height(picture):
            return int(re.search(r'viewBox="0 0 \d+ (\d+)"', picture.svg(GITHUB))[1])

        card = card_with("PR #16", "Test")
        self.assertEqual(height(card_with()), height(card) + height(card.button_rows[0][0]))
        self.assertEqual(card_with().height, card.height)
        with_two_rows = card_with("PR #16", "Test", "Test 2", "Test 3")
        self.assertEqual(with_two_rows.height, card.height + height(card.button_rows[0][0]))

    def test_buttons_share_a_file_only_if_they_look_the_same(self):
        contents = {}
        for labels in (
            ["PR #16", "Test"],
            ["PR #17", "Test"],
            ["PR #16"],
            ["Test", "PR #16"],
            ["PR #1", "PR #16", "Test"],
            ["Commit 111111111", "Test", "Test 2"],
            ["Commit 111111112", "PR #6", "Test 2"],
            ["PR #1", "Test", "Test 2", "Test 3"],
        ):
            for row in card_with(*labels).button_rows:
                for button in row:
                    self.assertRegex(button.name, r"^card-button-[a-z0-9-]+$")
                    svg = button.svg(GITHUB)
                    self.assertEqual(contents.setdefault(button.name, svg), svg)
        self.assertEqual(len(set(contents.values())), len(contents))
        self.assertIn("card-button-pr-16-1-of-2", contents)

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

    def all_cards(self, **settings):
        """The cards by their issue or change."""
        config = validated_config({**self.config, "layout": "cards", **settings})
        return {card.issue_or_change: card for card in cards(config, self.snapshot)}

    def shown_cards(self, **settings):
        return {ref: shown(card) for ref, card in self.all_cards(**settings).items()}

    def labels(self):
        return {ref: [label for label, _ in card.links] for ref, card in self.all_cards().items()}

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

    def test_every_row_of_the_table_has_a_card_that_opens_the_same_pages(self):
        """The card opens the page of the problem, and its buttons those of the fixes and the tests, in this order."""
        table = self.readme().split("| --- |\n")[1].split("\n\n")[0].splitlines()
        lines, all_shown = self.history(), list(self.shown_cards().values())
        self.assertEqual((len(lines), len(all_shown)), (18, 18))
        numbers_of_buttons = set()
        for row, line, card in zip(table, lines, all_shown, strict=True):
            date, project, title = re.match(r"\| (\S+) \| (\S+) \| \[(.+?)\]\(", row).groups()
            with self.subTest(title=title):
                box, _, gap = line.partition("</kbd>")
                self.assertTrue(box.startswith("<kbd><a href="))
                opened, in_dark = [self.opened_in(box, mode) for mode in ("light", "dark")]
                self.assertEqual(opened, re.findall(r"\]\((https://\S+?)\)", row))
                self.assertEqual(in_dark, opened)
                self.assertEqual(
                    (box.count("<a "), box.count("<img ")), (2 * len(opened), 2 * len(opened))
                )
                self.assertEqual(re.findall(r'<a href="([^"]+)"', gap), opened[:1])
                self.assertEqual(box.count("<br>"), 1 if len(opened) > 1 else 0)
                numbers_of_buttons.add(len(opened) - 1)
                self.assertEqual(card.project, project)
                self.assertEqual(" ".join(card.title), title.replace("\\", ""))
                year, _, day = date.split("‑")
                self.assertRegex(card.date, rf"^[A-Z][a-z][a-z] {int(day)}, {year}$")
        self.assertEqual(numbers_of_buttons, {0, 1, 2, 3})

    def opened_in(self, box, mode):
        """The pages that the pictures for light or for dark open. GitHub goes by the ending of the link."""
        links = re.findall(
            rf'<a href="([^"]+):~:#gh-{mode}-mode-only"><img src="data/card-[^"]+-{mode}\.svg" ',
            box,
        )
        # Without lines to open the page at, the ending comes after a "#" of its own.
        return [link.removesuffix("#") for link in links]

    def test_a_card_in_the_readme_has_its_files_its_width_and_its_words(self):
        def link(address, name, width, words):
            return "".join(
                f'<a href="{address}:~:#gh-{mode}-mode-only">'
                f'<img src="data/{name}-{mode}.svg" width="{width}" align="top" alt="{words}"></a>'
                for mode in ("light", "dark")
            )

        issue = f"https://github.com/{LAMP}/issues/1"
        (_, commit), (_, test), (_, test_2) = self.all_cards()[f"{LAMP}#1"].links
        self.assertIn(
            "<kbd>"
            + link(
                f"{issue}#",
                "card-made--up.lamp.issue-1",
                390,
                "lamp, Mar 4, 2026: The lamp stayed on after a power cut",
            )
            + "<br>"
            + link(
                f"{commit}#", "card-button-commit-111111111-1-of-3", "33.33%", "Commit 111111111"
            )
            + link(f"{test}#", "card-button-test-2-of-3", "33.33%", "Test")
            + link(test_2, "card-button-test-2-3-of-3", "33.33%", "Test 2")
            + f'</kbd>&#8288;<a href="{issue}" aria-hidden="true" tabindex="-1"><picture>'
            '<source media="(max-width: 440px)" srcset="data/card-gap.svg" width="0" height="140">'
            '<img src="data/card-gap.svg" width="8" height="140" align="absmiddle" alt="">'
            "</picture></a>",
            self.history(),
        )

    def test_the_rest_of_the_readme_stays_the_same(self):
        table, with_cards = self.readme(), self.readme(layout="cards")
        above_table, below_table = re.split(r"(?s)\| Date .+?(?=\n\n<details>)", table)
        above_cards, below_cards = re.split(r"(?s)<kbd>.+?(?=\n\n<details>)", with_cards)
        self.assertEqual(below_cards, below_table)
        self.assertEqual(
            above_cards,
            above_table.replace(
                "The table links problems, changes and tests where available.",
                "Each card opens its problem, and its buttons open the changes and tests "
                "where available.",
            ),
        )
        self.assertIn("### Monthly activity", below_cards)

    def test_the_buttons_name_the_change_and_the_tests(self):
        labels, all_shown = self.labels(), self.shown_cards()
        for ref, expected in (
            (f"{LAMP}#1", ["Commit 111111111", "Test", "Test 2"]),
            (f"{LAMP}#2", ["PR #3"]),
            (f"{PROJECT}#10", ["PR #11", "Test"]),
            # A fix without an issue: the card opens the commit, and so does its button.
            (f"{COMPASS}@{'a' * 40}", ["Commit aaaaaaaaa"]),
        ):
            with self.subTest(ref=ref):
                self.assertEqual((labels[ref], all_shown[ref].state), (expected, None))

    def test_a_card_without_a_fix_has_no_button_and_says_what_is_missing(self):
        labels, all_shown = self.labels(), self.shown_cards()
        for ref, state in (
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
                self.assertEqual((labels[ref], all_shown[ref].state), ([], state))

    def test_each_change_that_shares_the_fix_has_a_button(self):
        first, second = f"{PROJECT}!11", f"{PROJECT}!16"
        self.snapshot["items"][second]["date"] = self.snapshot["items"][first]["date"]
        entry = self.entry_titled("A page without a title stopped the build")
        entry["implementations"].append({"ref": second, "relation": "full"})
        self.assertEqual(self.labels()[f"{PROJECT}#10"], ["PR #11", "PR #16", "Test"])
        [test] = entry["regression_tests"]
        entry["regression_tests"].append({**test, "path": "tests/test_another_page.py"})
        labels = ["PR #11", "PR #16", "Test", "Test 2"]
        self.assertEqual(self.labels()[f"{PROJECT}#10"], labels)
        [line] = [line for line in self.history() if ".project.issue-10-" in line]
        for mode in ("light", "dark"):
            shown = re.findall(rf'-{mode}\.svg" width="50%" align="top" alt="([^"]+)"', line)
            self.assertEqual(shown, labels)
        # Two rows of buttons make the card higher, and the empty picture beside it too.
        self.assertEqual((line.count("<br>"), line.count('height="170"')), (2, 2))
        entry["regression_tests"] = []
        self.assertEqual(self.labels()[f"{PROJECT}#10"], ["PR #11", "PR #16"])

    def test_the_cards_are_those_of_the_listed_months(self):
        listed = self.shown_cards(months=2)
        self.assertEqual(
            {card.date.split()[0] for card in self.shown_cards().values()}, {"Jan", "Feb", "Mar"}
        )
        self.assertEqual({card.date.split()[0] for card in listed.values()}, {"Feb", "Mar"})
        self.assertEqual(len(self.history(months=2)), len(listed))
        self.snapshot["checked"] = "2027-12-31"
        self.assertEqual(self.shown_cards(months=1), {})
        self.assertTrue("<kbd>" not in self.readme(layout="cards", months=1))

    def test_a_log_without_an_entry_has_no_card(self):
        self.config["entries"] = []
        self.snapshot["auto"] = {}
        self.assertEqual(self.shown_cards(), {})
        self.assertIn("No bugs listed yet.", self.readme(layout="cards"))

    def test_cards_and_charts_do_not_depend_on_each_other(self):
        """Four READMEs: with neither, with one of them and with both."""
        with_neither, with_charts = self.readme(), self.readme(charts=True)
        with_cards, with_both = self.readme(layout="cards"), self.readme(
            layout="cards", charts=True
        )
        [charts] = re.findall(r"(?m)^<p>\n(?:<a .+\n){2}</p>\n\n", with_charts)
        self.assertEqual(with_both.count(charts), 1)
        self.assertEqual(
            re.findall(r"(?m)^<kbd>.+\n", with_both), [f"{x}\n" for x in self.history()]
        )
        without_charts, activity, _ = with_cards.partition("\n### Monthly activity\n")
        self.assertTrue(activity)
        self.assertEqual(with_both.replace(charts, ""), without_charts)
        self.assertTrue("<picture>" not in with_neither and "<img " not in with_neither)

    def test_a_title_from_github_is_shown_only_if_the_settings_ask_for_it(self):
        self.snapshot["auto"][f"{LAMP}#4"]["title"] = 'A "title" <b>by</b> somebody & else'
        self.assertEqual(self.shown_cards()[f"{LAMP}#4"].title, ["Public issue #4"])
        card = self.shown_cards(issue_titles=True)[f"{LAMP}#4"]
        self.assertEqual(card.title, ['A "title" <b>by</b> somebody & else'])
        [line] = [
            line
            for line in self.history(issue_titles=True)
            if "card-made--up.lamp.issue-4-" in line
        ]
        words = re.match(r'<kbd>(?:<a [^<>]+><img [^<>]+ alt="([^"<>]*)"></a>){2}', line)
        self.assertEqual(unescape(words[1]), card.description)

    def test_the_same_records_give_the_same_cards(self):
        config = validated_config({**self.config, "layout": "cards"})
        first, second = [
            card_files(cards(config, self.snapshot), picture_colors(config)) for _ in range(2)
        ]
        self.assertGreater(len(first), 2 * 18)
        self.assertEqual(list(first.items()), list(second.items()))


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
        self.buttons = {}
        self.fix(4)
        github_patch = patch("fixlog.cli.GitHub", return_value=self.github)
        github_patch.start()
        self.addCleanup(github_patch.stop)

    def fix(self, *numbers):
        """One commit fixes these issues. The label of its button starts with the first digits of its hash."""
        for number in numbers:
            self.github.add_issue("octo/lamp", number, by="octo")
        message = ", ".join(f"Fixes #{number}" for number in numbers)
        sha = self.github.add_commit("octo/lamp", "octo", message)
        self.buttons |= dict.fromkeys(numbers, f"commit-{sha[:9]}")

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
        """The pictures for the fixes of these issues: a card and its button for each, and the gap between cards."""
        names = [
            name
            for number in numbers
            for name in (
                f"card-octo.lamp.issue-{number}",
                f"card-button-{self.buttons[number]}-1-of-1",
            )
        ]
        return {GAP} | {
            Path("data", f"{name}-{mode}.svg") for name in names for mode in ("light", "dark")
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
        self.save_settings(layout="cards", exclude=["octo/lamp#4", "octo/lamp#5"])
        self.cli("sync")
        self.assert_pictures(set())

    def test_a_button_of_two_cards_stays_until_both_are_gone(self):
        self.fix(5, 6)
        self.save_settings(layout="cards")
        self.cli("sync")
        self.assertEqual(self.buttons[5], self.buttons[6])
        self.assertEqual(len(self.card_files(4, 5, 6)), 1 + 2 * (3 + 2))
        self.assert_pictures(self.card_files(4, 5, 6))
        for hidden, rest in (([5], [4, 6]), ([5, 6], [4])):
            self.save_settings(layout="cards", exclude=[f"octo/lamp#{n}" for n in hidden])
            self.cli("sync")
            self.assert_pictures(self.card_files(*rest))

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

    def test_an_edited_or_deleted_picture_is_written_again(self):
        self.save_settings(layout="cards")
        self.cli("sync")
        for name in self.card_files(4):
            path = self.root / name
            content = path.read_text()
            for change in ("edit", "delete"):
                with self.subTest(name=name, change=change):
                    if change == "delete":
                        path.unlink()
                    else:
                        path.write_text(content + " ")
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
            pictures = [name for name in self.card_files(4) if name.stem.endswith(mode)]
            self.assertEqual(len(pictures), 2)
            for name in pictures:
                svg = (self.root / name).read_text()
                self.assertIn(f"font-weight: 600; fill: {color} }}", svg)
                self.assertNotIn(THEMES["github"][mode].accent, svg)

    def test_the_files_of_earlier_versions_are_removed(self):
        """They had one picture for light and dark."""
        for settings, pictures in (({"layout": "cards"}, self.card_files(4)), ({}, set())):
            for command in ("sync", "build"):
                with self.subTest(settings=settings, command=command):
                    self.save_settings(**settings)
                    self.cli("sync")
                    for name in self.card_files(4) - {GAP}:
                        old = self.root / name.with_stem(name.stem.rpartition("-")[0])
                        old.write_text(f"{MARK}\n<svg/>\n")
                    self.assertIn("run fixlog build", self.cli("check", rc=2))
                    self.cli(command)
                    self.assert_pictures(pictures)

    def test_pictures_of_your_own_stay(self):
        own = {
            self.root / "data" / name: f"{name} is mine"
            for name in (
                "card-business-light.svg",
                "card-octo.lamp.issue-9-dark.svg",
                "card-octo.lamp.issue-4.svg",
                "card-button-test-9-of-9-light.svg",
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

    def test_a_file_of_your_own_with_the_name_of_a_picture_is_never_replaced(self):
        self.save_settings()
        self.cli("sync")
        before = self.outputs()
        for name in self.card_files(4):
            with self.subTest(name=name):
                (self.root / name).write_text("mine")
                self.save_settings(layout="cards")
                for command in ("sync", "build"):
                    self.assertIn(f"non-generated {name}", self.cli(command, rc=2))
                self.assertEqual((self.root / name).read_text(), "mine")
                self.assertEqual(self.outputs(), before)
                self.assertEqual(self.pictures(), {name})
                self.save_settings()
                self.cli("sync")
                self.assertEqual((self.root / name).read_text(), "mine")
                (self.root / name).unlink()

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
