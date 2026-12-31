"""With "charts" the README shows its fixes in two pictures, which Fixlog keeps in data/ in light and dark."""

from datetime import date
from html import unescape
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ElementTree

from fixlog.charts import CHART_FILES, fixes_by_project_chart, fixes_over_time_chart
from fixlog.model import Problem, validated_config
from fixlog.render import MARK, charts, picture, render
from fixlog.themes import THEMES
from tests import test_cli as fixture
from tests.fake_github import FakeGitHub

ROOT = Path(__file__).resolve().parents[1]
MADE_UP_LOG = ROOT / "tests/made_up_log"
SVG = "{http://www.w3.org/2000/svg}"
GITHUB = THEMES["github"]
OVER_TIME, BY_PROJECT = Path("data/fixes-over-time.svg"), Path("data/fixes-by-project.svg")


def numbers(element, *names):
    return [float(element.get(name)) for name in names]


def color_rules(svg):
    """The colors of an SVG file for light and for dark: a class of shapes, such as "bar", and its color."""
    [style] = re.findall(r"(?s)<style>\n(.+?)</style>", svg)
    in_light, in_dark = re.fullmatch(
        r"(?s)(.+)@media \(prefers-color-scheme: dark\) \{\n(.+)\}\n", style
    ).groups()
    return {
        mode: {
            name.strip().removeprefix("."): color
            for names, color in re.findall(r"(?m)^([^{]+) \{[^}]*(#[0-9a-f]{6}) \}$", rules)
            for name in names.split(",")
        }
        for mode, rules in (("light", in_light), ("dark", in_dark))
    }


class Picture:
    """What a reader sees in an SVG file: its texts and its bars."""

    def __init__(self, svg):
        self.root = ElementTree.fromstring(svg)
        self.width, self.height = numbers(self.root, "width", "height")
        self.texts = [element for element in self.root.iter(SVG + "text")]
        self.words = ["".join(element.itertext()) for element in self.texts]
        self.bars = [
            numbers(element, "x", "y", "width", "height")
            for element in self.root.iter(SVG + "rect")
            if element.get("class") == "bar"
        ]


def months_back(month, count):
    """The month that many months before, such as 2025-12 for one month before 2026-01."""
    year, number = map(int, month.split("-"))
    year, number = divmod(12 * year + number - 1 - count, 12)
    return f"{year:04}-{number + 1:02}"


class FixesOverTime(unittest.TestCase):
    def columns(self, fixes, last_month, first_month=None):
        """The columns that hold a fix, as the picture's description names them."""
        chart = fixes_over_time_chart(fixes, first_month, last_month)
        return dict(
            (name, int(count)) for name, count in re.findall(r"([^:,.]+): (\d+)", chart.description)
        )

    def picture(self, fixes, last_month, first_month=None):
        chart = fixes_over_time_chart(fixes, first_month, last_month)
        return Picture(chart.svg(GITHUB))

    def period(self, fixes, last_month, first_month=None):
        description = fixes_over_time_chart(fixes, first_month, last_month).description
        return re.match(r"[\d,]+ fix(?:es)? by (month|year), (.+?)\. ", description).groups()

    def assert_fits(self, picture, bars):
        """Every bar can be seen, stands apart from the next one and stays inside the picture."""
        self.assertEqual(len(picture.bars), bars)
        for x, y, width, height in picture.bars:
            self.assertGreaterEqual(x, 0)
            self.assertLessEqual(x + width, picture.width)
            self.assertGreaterEqual(y, 40)
            self.assertLessEqual(y + height, picture.height)
            self.assertGreaterEqual(width, 4)
            self.assertGreaterEqual(height, 2)
        ends = [x + width for x, _, width, _ in picture.bars]
        for end, (x, *_) in zip(ends, picture.bars[1:]):
            self.assertGreaterEqual(x - end, 1)

    def test_each_month_has_its_place_also_one_without_a_fix(self):
        picture = self.picture({"2026-01": 2, "2026-02": 1, "2026-06": 4}, "2026-06")
        self.assert_fits(picture, 3)
        january, february, june = [x for x, *_ in picture.bars]
        self.assertAlmostEqual(june - january, 5 * (february - january), delta=1)

    def test_the_height_of_a_bar_shows_its_number_of_fixes(self):
        picture = self.picture({"2026-01": 2, "2026-02": 1, "2026-06": 4}, "2026-06")
        two, one, four = [height for *_, height in picture.bars]
        self.assertAlmostEqual(two, 2 * one, delta=0.2)
        self.assertAlmostEqual(four, 4 * one, delta=0.3)
        self.assertEqual(len({y + height for _, y, _, height in picture.bars}), 1)

    def test_the_last_column_is_the_month_of_the_check_even_after_quiet_months(self):
        for last_month in ("2026-03", "2026-04", "2026-12", "2027-02"):
            with self.subTest(last_month=last_month):
                fixes = {"2026-01": 1, "2026-03": 2}
                self.assertEqual(
                    self.period(fixes, last_month), ("month", f"2026-01 to {last_month}")
                )
                picture = self.picture(fixes, last_month)
                self.assert_fits(picture, 2)
        quiet = self.picture({"2026-01": 1}, "2026-12").bars[0]
        self.assertLess(quiet[0] + quiet[2], 100)

    def test_the_first_column_is_the_first_listed_month_if_there_is_one(self):
        fixes = {"2026-05": 1}
        self.assertEqual(self.period(fixes, "2026-06"), ("month", "2026-05 to 2026-06"))
        self.assertEqual(self.period(fixes, "2026-06", "2026-01"), ("month", "2026-01 to 2026-06"))

    def test_sixty_months_are_months_and_more_are_years(self):
        last_month = "2026-12"
        for count, expected in (
            (60, ("month", "2022-01 to 2026-12")),
            (61, ("year", "2021 to 2026")),
            (24, ("month", "2025-01 to 2026-12")),
            (25, ("month", "2024-12 to 2026-12")),
        ):
            with self.subTest(months=count):
                first_month = months_back(last_month, count - 1)
                self.assertEqual(self.period({first_month: 1}, last_month), expected)
                self.assertEqual(self.period({last_month: 1}, last_month, first_month), expected)

    def test_a_year_has_all_the_fixes_of_its_months(self):
        fixes = {"2015-01": 1, "2015-12": 2, "2016-01": 4, "2026-12": 8}
        self.assertEqual(self.columns(fixes, "2026-12"), {" 2015": 3, " 2016": 4, " 2026": 8})

    def test_what_is_older_than_the_last_sixty_years_shares_one_column(self):
        last_month = "2026-05"
        self.assertEqual(
            self.columns({"1967-01": 1, "2026-01": 2}, last_month), {" 1967": 1, " 2026": 2}
        )
        for fixes, before in (
            ({"1966-12": 1, "2026-01": 2}, 1),
            ({"0001-01": 1, "1500-06": 3, "1966-12": 1, "2026-01": 2}, 5),
        ):
            with self.subTest(fixes=fixes):
                self.assertEqual(
                    self.columns(fixes, last_month), {" before 1967": before, " 2026": 2}
                )
                self.assert_fits(self.picture(fixes, last_month), 2)

    def test_a_fix_after_the_check_is_counted_in_a_last_column_of_its_own(self):
        for fixes, last_month, expected in (
            ({"2026-01": 1, "2026-03": 2}, "2026-02", {" 2026-01": 1, " later": 2}),
            ({"2026-03": 2, "2099-01": 1}, "2026-02", {" later": 3}),
            ({"2015-01": 1, "2027-01": 2}, "2026-12", {" 2015": 1, " later": 2}),
            # The later months of the check's own year belong to that year.
            ({"2015-01": 1, "2026-12": 2}, "2026-03", {" 2015": 1, " 2026": 2}),
        ):
            with self.subTest(fixes=fixes, last_month=last_month):
                self.assertEqual(self.columns(fixes, last_month), expected)
                self.assert_fits(self.picture(fixes, last_month), len(expected))

    def test_sixty_columns_fit_and_so_do_two_more_at_the_ends(self):
        fixes = {months_back("2026-12", 59 - number): 1 for number in range(60)}
        self.assert_fits(self.picture(fixes, "2026-12"), 60)
        full = {f"{year}-06": 1 for year in range(1960, 2031)}
        self.assert_fits(self.picture(full, "2026-12"), 62)

    def test_one_large_month_leaves_the_small_ones_visible(self):
        fixes = {months_back("2026-12", number): 1 for number in range(12)} | {"2026-06": 480}
        self.assert_fits(self.picture(fixes, "2026-12"), 12)

    def test_the_numbers_above_the_bars_do_not_touch(self):
        for months, count in ((3, 5), (12, 7), (12, 1234), (36, 9), (36, 480), (60, 9), (60, 12)):
            with self.subTest(months=months, count=count):
                fixes = {months_back("2026-12", number): count for number in range(months)}
                picture = self.picture(fixes, "2026-12")
                shown = [
                    (float(text.get("x")), len(words))
                    for text, words in zip(picture.texts, picture.words)
                    if words == str(count) and text.get("text-anchor") == "middle"
                ]
                self.assertTrue(shown)
                for (x, digits), (next_x, _) in zip(shown, shown[1:]):
                    self.assertGreaterEqual(next_x - x, 7 * digits)

    def test_the_labels_below_the_bars_do_not_touch_and_the_last_one_is_there(self):
        for months, last_month in (
            (1, "2026-12"),
            (2, "2026-01"),
            (13, "2026-01"),
            (14, "2026-02"),
            (15, "2026-02"),
            (29, "2026-03"),
            (44, "2026-04"),
            (37, "2026-12"),
            (60, "2026-11"),
            (61, "2026-12"),
            (600, "2026-12"),
            (900, "2026-12"),
        ):
            with self.subTest(months=months, last_month=last_month):
                first_month = months_back(last_month, months - 1)
                picture = self.picture({first_month: 1, last_month: 1}, last_month)
                rows = {}
                for text, words in zip(picture.texts, picture.words):
                    if (
                        text.get("text-anchor") == "middle"
                        and not words.isdecimal()
                        or (re.fullmatch(r"\d{4}", words))
                    ):
                        rows.setdefault(text.get("y"), []).append((float(text.get("x")), words))
                self.assertTrue(rows)
                for labels in rows.values():
                    for (x, words), (next_x, next_words) in zip(labels, labels[1:]):
                        half_widths = 3.5 * (len(words) + len(next_words))
                        self.assertGreaterEqual(next_x - x, half_widths, (words, next_words))
                    self.assertGreaterEqual(labels[0][0] - 3.5 * len(labels[0][1]), 0)
                    self.assertLessEqual(labels[-1][0] + 3.5 * len(labels[-1][1]), picture.width)
                month_or_year = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()[
                    int(last_month[5:]) - 1
                ]
                if months > 60:
                    month_or_year = last_month[:4]
                self.assertIn(month_or_year, picture.words)

    def test_a_year_stands_below_a_month_of_that_year(self):
        names = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
        for last_month in [f"2026-{number:02}" for number in range(1, 13)]:
            for months in (1, 2, 3, 5, 12, 13, 14, 15, 24, 27, 38, 47, 60):
                with self.subTest(last_month=last_month, months=months):
                    picture = self.picture(
                        {last_month: 1}, last_month, months_back(last_month, months - 1)
                    )
                    shown = [
                        (float(text.get("x")), words)
                        for text, words in zip(picture.texts, picture.words)
                        if text.get("class") == "label"
                    ]
                    months_of_columns = {
                        round(20 + (index + 0.5) * 360 / months, 1): months_back(
                            last_month, months - 1 - index
                        )
                        for index in range(months)
                    }
                    month_labels = [(x, words) for x, words in shown if words in names]
                    for x, words in month_labels:
                        self.assertEqual(words, names[int(months_of_columns[x][5:]) - 1])
                    years = [(x, words) for x, words in shown if words not in names]
                    self.assertTrue(years)
                    for x, year in years:
                        self.assertEqual(months_of_columns[x][:4], year)
                        nearest, _ = min(month_labels, key=lambda label: abs(label[0] - x))
                        self.assertEqual(months_of_columns[nearest][:4], year)

    def test_the_columns_for_what_is_before_and_after_all_years_have_a_name(self):
        fixes = {"1950-01": 1, "2000-01": 1, "2099-01": 1}
        words = self.picture(fixes, "2026-12").words
        self.assertIn("<1967", words)
        self.assertIn("later", words)
        self.assertIn("2000", words)

    def test_the_picture_and_its_description_have_the_same_numbers(self):
        fixes = {"2026-01": 2, "2026-02": 1, "2026-06": 4}
        chart = fixes_over_time_chart(fixes, None, "2026-06")
        self.assertEqual(
            chart.description,
            "7 fixes by month, 2026-01 to 2026-06. 2026-01: 2, 2026-02: 1, 2026-06: 4.",
        )
        picture = Picture(chart.svg(GITHUB))
        self.assertEqual([word for word in picture.words if word.isdecimal()][:3], ["2", "1", "4"])
        self.assertIn("Fixes by month", picture.words)
        self.assertIn("7 fixes", picture.words)
        self.assertEqual(picture.root.find(SVG + "title").text, chart.description)
        one = fixes_over_time_chart({"2010-06": 1}, None, "2026-06")
        self.assertEqual(one.description, "1 fix by year, 2010 to 2026. 2010: 1.")
        self.assertIn("1 fix", Picture(one.svg(GITHUB)).words)


class FixesByProject(unittest.TestCase):
    def picture(self, fixes):
        return Picture(fixes_by_project_chart(fixes).svg(GITHUB))

    def test_the_project_with_most_fixes_comes_first_and_the_length_shows_the_number(self):
        chart = fixes_by_project_chart({"compass": 2, "octo/lamp": 4, "bridge": 2, "atlas": 1})
        self.assertEqual(
            chart.description,
            "9 fixes by project. octo/lamp: 4, bridge: 2, compass: 2, atlas: 1.",
        )
        picture = Picture(chart.svg(GITHUB))
        self.assertEqual(
            [word for word in picture.words if "Fixes" not in word and "projects" not in word],
            ["octo/lamp", "4", "bridge", "2", "compass", "2", "atlas", "1"],
        )
        self.assertIn("4 projects", picture.words)
        four, two, also_two, one = [width for _, _, width, _ in picture.bars]
        self.assertEqual(two, also_two)
        self.assertAlmostEqual(four, 2 * two, delta=0.2)
        self.assertAlmostEqual(four, 4 * one, delta=0.3)
        self.assertEqual(picture.root.find(SVG + "title").text, chart.description)

    def test_the_first_five_have_a_bar_and_the_others_share_a_line(self):
        five = {f"project-{number}": 9 - number for number in range(5)}
        self.assertEqual(len(self.picture(five).bars), 5)
        self.assertFalse([word for word in self.picture(five).words if "more" in word])
        for others, line in (
            ({"zebra": 1}, "and 1 more project with 1 fix"),
            ({"zebra": 1, "yak": 2}, "and 2 more projects with 3 fixes"),
        ):
            with self.subTest(others=others):
                chart = fixes_by_project_chart(five | others)
                picture = Picture(chart.svg(GITHUB))
                self.assertEqual(len(picture.bars), 5)
                self.assertIn(line, picture.words)
                self.assertTrue(chart.description.endswith(f", {line}."), chart.description)

    def test_a_long_name_is_shown_in_full_and_stays_in_the_picture(self):
        owner, name = "o" * 39, "Long-name_with.dots" * 5 + "-tail"
        for project in (name[:48], name[:49], f"{owner}/{name}"[:140]):
            with self.subTest(length=len(project)):
                picture = self.picture({project: 1, "lamp": 1})
                self.assertIn(project, "".join(picture.words))
                for text, words in zip(picture.texts, picture.words):
                    if text.get("text-anchor") == "start":
                        # The widest of the usual fixed-width fonts are 0.62 of their size.
                        size = float(text.get("font-size", 12))
                        self.assertLessEqual(float(text.get("x")) + 0.62 * size * len(words), 400)

    def test_nothing_lies_on_top_of_something_else_or_below_the_picture(self):
        long_name = "o" * 39 + "/" + "x" * 100
        for fixes in (
            {"lamp": 1, "compass": 1},
            {f"project-{number}": 1 for number in range(9)},
            {f"{long_name[:-1]}{number}": 1 for number in range(9)},
        ):
            with self.subTest(projects=len(fixes)):
                picture = self.picture(fixes)
                baselines = sorted(
                    float(text.get("y"))
                    for text, words in zip(picture.texts, picture.words)
                    if text.get("x") == "20.0"
                )
                for baseline, next_baseline in zip(baselines, baselines[1:]):
                    self.assertGreaterEqual(next_baseline - baseline, 12)
                self.assertLessEqual(baselines[-1] + 4, picture.height)
                for _, y, _, height in picture.bars:
                    self.assertFalse(
                        [b for b in baselines if b - 9 < y + height and b + 3 > y], (y, height)
                    )


class Themes(unittest.TestCase):
    def luminance(self, color):
        self.assertRegex(color, r"\A#[0-9a-f]{6}\Z")
        parts = [int(color[start : start + 2], 16) / 255 for start in (1, 3, 5)]
        red, green, blue = [
            part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4 for part in parts
        ]
        return 0.2126 * red + 0.7152 * green + 0.0722 * blue

    def contrast(self, color, background):
        lighter, darker = sorted(map(self.luminance, (color, background)), reverse=True)
        return (lighter + 0.05) / (darker + 0.05)

    def test_every_theme_can_be_read_in_light_and_dark(self):
        """The contrasts are the ones that WCAG 2 asks for: 4.5 for text and 3 for the shapes of a chart."""
        for name, modes in THEMES.items():
            self.assertRegex(name, r"\A[a-z0-9]+(-[a-z0-9]+)*\Z")
            self.assertEqual(list(modes), ["light", "dark"])
            for mode, colors in modes.items():
                with self.subTest(theme=name, mode=mode):
                    background = colors.background
                    self.assertGreaterEqual(self.contrast(colors.text, background), 4.5)
                    self.assertGreaterEqual(self.contrast(colors.secondary_text, background), 4.5)
                    self.assertGreaterEqual(self.contrast(colors.accent, background), 3)
                    self.assertTrue(self.luminance(colors.border) >= 0)
            self.assertGreater(
                self.luminance(modes["light"].background), self.luminance(modes["dark"].background)
            )

    def test_the_pictures_use_the_colors_of_the_theme_and_no_others(self):
        for name, modes in THEMES.items():
            for chart in (
                fixes_over_time_chart({"2026-01": 1}, None, "2026-02"),
                fixes_by_project_chart({"lamp": 1, "compass": 2}),
            ):
                with self.subTest(theme=name, chart=chart.name):
                    svg = chart.svg(modes)
                    self.assert_colors(svg, modes)
                    for mode, colors in modes.items():
                        rules = color_rules(svg)[mode]
                        self.assertEqual(
                            [
                                rules[shape]
                                for shape in ("background", "title", "text", "line", "bar")
                            ],
                            [
                                colors.background,
                                colors.text,
                                colors.secondary_text,
                                colors.border,
                                colors.accent,
                            ],
                        )

    def assert_colors(self, svg, modes):
        """The picture has these colors for light and for dark, a color for every shape, and nothing else decides it."""
        rules = color_rules(svg)
        for mode, colors in modes.items():
            self.assertEqual(set(rules[mode].values()), set(colors))
        self.assertEqual(list(rules["light"]), list(rules["dark"]))
        self.assertEqual(len(re.findall(r"#[0-9a-fA-F]{3,8}\b", svg)), 2 * len(set(modes["light"])))
        shapes = svg.split("</style>")[1]
        self.assertTrue(
            "fill=" not in shapes and "stroke=" not in shapes and "style=" not in shapes
        )
        for shape in re.findall(r"<(?:rect|path|circle|line) [^>]*>", shapes):
            self.assertIn(re.search(r'class="([^"]+)"', shape)[1], rules["light"])


class ChartsInTheReadme(unittest.TestCase):
    def setUp(self):
        self.config = json.loads((MADE_UP_LOG / "fixlog.json").read_text(encoding="utf-8"))
        self.snapshot = json.loads((MADE_UP_LOG / "data/records.json").read_text(encoding="utf-8"))

    def readme(self, **settings):
        return render(validated_config({**self.config, **settings}), self.snapshot)

    def charts(self, **settings):
        return charts(validated_config({**self.config, **settings}), self.snapshot)

    def test_without_charts_the_readme_stays_what_it_was(self):
        readme = (MADE_UP_LOG / "README.md").read_text(encoding="utf-8")
        for settings in ({}, {"charts": False}, {"theme": "tokyo-night"}, {"color": "purple"}):
            with self.subTest(settings=settings):
                self.assertEqual(self.readme(**settings), readme)
                self.assertEqual(self.charts(**settings), [])

    def test_the_pictures_stand_between_the_summary_and_the_history(self):
        plain = self.readme()
        readme = self.readme(charts=True)
        pictures = re.findall(r"(?m)^<img .*>$", readme)
        self.assertEqual(len(pictures), 2)
        without_table, table, _ = plain.partition("\n### Monthly activity\n")
        self.assertTrue(table)
        paragraph = "\n".join(["<p>", *pictures, "</p>"])
        self.assertEqual(readme.replace(paragraph + "\n\n", ""), without_table)
        self.assertIn(paragraph + "\n\n## History\n", readme)
        for picture, name, chart in zip(
            pictures, ("fixes-over-time", "fixes-by-project"), self.charts(charts=True)
        ):
            self.assertEqual(
                picture,
                f'<img src="data/{name}.svg" width="400" alt="{chart.description}">',
            )

    def test_with_the_pictures_there_is_no_table_by_month(self):
        """The first picture shows the same counts, and the list has the date of each fix."""
        for checked, column, months in (("2026-12-31", "month", 24), ("2036-12-31", "year", 240)):
            self.snapshot["checked"] = checked
            for settings in ({}, {"layout": "list"}, {"months": months}):
                with self.subTest(column=column, settings=settings):
                    self.assertIn("### Monthly activity", self.readme(**settings))
                    readme = self.readme(charts=True, **settings)
                    self.assertIn(f" by {column}, ", readme)
                    self.assertTrue("Monthly activity" not in readme)
                    self.assertTrue(readme.endswith("\n</details>\n"))

    def test_the_pictures_count_what_the_summary_counts(self):
        for settings in ({}, {"months": 2}, {"months": 12}, {"layout": "list"}):
            with self.subTest(settings=settings):
                [fixes, projects] = re.search(
                    r"\*\*(\d+) recorded fix(?:es)?\*\*.*? across (\d+) public",
                    self.readme(charts=True, **settings),
                ).groups()
                for chart in self.charts(charts=True, **settings):
                    total, _, columns = chart.description.partition(". ")
                    self.assertTrue(total.startswith(f"{fixes} fix"), total)
                    self.assertEqual(
                        sum(map(int, re.findall(r": (\d+)", columns)))
                        + sum(map(int, re.findall(r"with (\d+) fix", columns))),
                        int(fixes),
                    )
                over_time, by_project = self.charts(charts=True, **settings)
                self.assertIn(f"{projects} projects", Picture(by_project.svg(GITHUB)).words)

    def test_months_start_the_first_picture_with_the_first_listed_month(self):
        checked = self.snapshot["checked"][:7]
        for months in (1, 7, 60):
            with self.subTest(months=months):
                [over_time, *_] = self.charts(charts=True, months=months)
                self.assertIn(
                    f"by month, {months_back(checked, months - 1)} to {checked}. ",
                    over_time.description,
                )

    def test_a_log_without_a_date_of_its_check_ends_with_its_last_fix(self):
        del self.snapshot["checked"]
        [over_time, _] = self.charts(charts=True)
        last_fix = re.findall(r"(\d{4}-\d\d): \d+", over_time.description)[-1]
        self.assertIn(f" to {last_fix}. ", over_time.description)

    def test_a_log_without_a_fix_has_no_picture(self):
        self.config["entries"] = []
        self.snapshot["auto"] = {}
        self.assertEqual(self.charts(charts=True), [])
        self.assertEqual(self.readme(charts=True), self.readme())

    def test_a_name_from_the_records_cannot_leave_its_place(self):
        """The names in the records are checked, so this only makes sure of the picture and its line in the README."""
        chart = fixes_by_project_chart({'a"><script>&': 1, "lamp": 1})
        self.assertIn('a"><script>&', Picture(chart.svg(GITHUB)).words)
        [alt] = re.findall(r'alt="([^"<>]*)">$', picture(chart))
        self.assertEqual(unescape(alt), chart.description)

    def test_a_name_with_an_underscore_is_shown_as_it_is(self):
        """In the text of a README such a name needs a backslash, and in a picture it doesn't."""
        records = json.dumps(self.snapshot).replace("/compass", "/my_compass")
        settings = json.dumps(self.config).replace("/compass", "/my_compass")
        self.assertNotEqual(settings + records, json.dumps(self.config) + json.dumps(self.snapshot))
        self.config, self.snapshot = json.loads(settings), json.loads(records)
        [_, by_project] = self.charts(charts=True)
        self.assertTrue([w for w in Picture(by_project.svg(GITHUB)).words if "my_compass" in w])
        self.assertNotIn("\\", by_project.description)

    def test_the_same_records_give_the_same_pictures(self):
        first, second = [
            [chart.svg(GITHUB) for chart in self.charts(charts=True)] for _ in range(2)
        ]
        self.assertEqual(first, second)

    def test_other_values_of_the_settings_are_refused(self):
        for value in ("true", 1, 0, None, [], "github"):
            with self.subTest(charts=value):
                with self.assertRaisesRegex(Problem, '^The "charts" must be true or false.$'):
                    self.readme(charts=value)
        for value in ("GitHub", "", None, True, ["github"], {}, "github "):
            with self.subTest(theme=value):
                with self.assertRaisesRegex(
                    Problem, '^The "theme" must be "github" or "tokyo-night".$'
                ):
                    self.readme(charts=True, theme=value)


class ChartFiles(unittest.TestCase):
    cli = fixture.Run.cli
    outputs = fixture.Run.outputs

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.github = FakeGitHub()
        self.github.add_account("octo")
        for repository in ("octo/compass", "octo/lamp"):
            self.github.add_repository(repository)
        self.fix("octo/lamp", 4)
        github_patch = patch("fixlog.cli.GitHub", return_value=self.github)
        github_patch.start()
        self.addCleanup(github_patch.stop)

    def fix(self, repository, number):
        self.github.add_issue(repository, number, by="octo")
        self.github.add_commit(repository, "octo", f"Fixes #{number}")

    def save_settings(self, **settings):
        config = {
            "version": 1,
            "user": "octo",
            "repositories": ["octo/*"],
            "entries": [],
            "exclude": [],
        }
        (self.root / "fixlog.json").write_text(json.dumps(config | settings))

    def files(self):
        return {
            path.relative_to(self.root)
            for path in self.root.rglob("*")
            if path.is_file() and path.name != "fixlog.json"
        }

    def assert_files(self, *pictures):
        self.assertEqual(self.files(), {Path("README.md"), Path("data/records.json"), *pictures})
        readme = (self.root / "README.md").read_text()
        self.assertEqual(
            set(map(Path, re.findall(r'(?:src|srcset)="([^"]+)"', readme))), set(pictures)
        )
        self.cli("check")

    def test_only_a_log_with_charts_has_pictures(self):
        self.save_settings()
        self.cli("sync")
        self.assert_files()
        without_charts = self.outputs()
        self.save_settings(charts=True)
        self.assertIn("run fixlog build", self.cli("check", rc=2))
        self.cli("build")
        self.assert_files(OVER_TIME)
        self.save_settings(charts=False)
        self.assertIn("run fixlog build", self.cli("check", rc=2))
        self.cli("build")
        self.assert_files()
        self.assertEqual(self.outputs(), without_charts)

    def test_the_second_picture_comes_and_goes_with_the_second_project(self):
        self.save_settings(charts=True)
        self.cli("sync")
        self.assert_files(OVER_TIME)
        self.fix("octo/compass", 5)
        self.cli("sync")
        self.assert_files(OVER_TIME, BY_PROJECT)
        self.save_settings(charts=True, exclude=["octo/compass#5"])
        self.cli("sync")
        self.assert_files(OVER_TIME)

    def test_a_sync_without_news_brings_the_pictures_up_to_date(self):
        self.save_settings(charts=True)
        self.cli("sync")
        path = self.root / OVER_TIME
        picture = path.read_bytes()
        for change in ("edit", "delete"):
            with self.subTest(change=change):
                if change == "delete":
                    path.unlink()
                else:
                    path.write_bytes(picture.replace(b"Fixes by month", b"Fixes"))
                self.assertIn("run fixlog build", self.cli("check", rc=2))
                self.cli("sync", "--changes-only")
                self.assertEqual(path.read_bytes(), picture)
                self.cli("check")

    def test_another_theme_changes_the_pictures_and_not_the_readme(self):
        self.save_settings(charts=True)
        self.cli("sync")
        before = self.outputs()
        self.save_settings(charts=True, theme="tokyo-night")
        self.assertIn("run fixlog build", self.cli("check", rc=2))
        self.cli("build")
        self.assert_files(OVER_TIME)
        self.assertEqual(self.outputs(), before)
        colors = color_rules((self.root / OVER_TIME).read_text())
        for mode in ("light", "dark"):
            self.assertEqual(colors[mode]["bar"], THEMES["tokyo-night"][mode].accent)

    def test_colors_of_your_own_change_the_pictures_and_not_the_readme(self):
        self.save_settings(charts=True)
        self.fix("octo/compass", 5)
        self.cli("sync")
        before = self.outputs()
        pictures = [(self.root / path).read_text() for path in (OVER_TIME, BY_PROJECT)]
        colors = {"color": "#8250df, #a371f7", "background_color": "#fff8e7, #000000"}
        self.save_settings(charts=True, **colors)
        self.assertIn("run fixlog build", self.cli("check", rc=2))
        self.cli("build")
        self.assert_files(OVER_TIME, BY_PROJECT)
        self.assertEqual(self.outputs(), before)
        for path, picture in zip((OVER_TIME, BY_PROJECT), pictures):
            for position, theme in enumerate(THEMES["github"].values()):
                for old, name in ((theme.accent, "color"), (theme.background, "background_color")):
                    self.assertEqual(picture.count(old), 1)
                    picture = picture.replace(old, colors[name].split(", ")[position])
            self.assertEqual((self.root / path).read_text(), picture)
        self.save_settings(charts=True)
        self.cli("build")
        self.assertEqual(
            [(self.root / path).read_text() for path in (OVER_TIME, BY_PROJECT)], pictures
        )

    def test_the_files_of_earlier_versions_are_removed(self):
        """They had one picture for light and one for dark."""
        old = [
            Path("data", f"{name}-{mode}.svg")
            for name in ("fixes-over-time", "fixes-by-project")
            for mode in ("light", "dark")
        ]
        for settings, pictures in (({"charts": True}, [OVER_TIME]), ({}, [])):
            for command in ("sync", "build"):
                with self.subTest(settings=settings, command=command):
                    self.save_settings(**settings)
                    self.cli("sync")
                    for path in old:
                        (self.root / path).write_text(f"{MARK}\n<svg/>\n")
                    self.assertIn("run fixlog build", self.cli("check", rc=2))
                    self.cli(command)
                    self.assert_files(*pictures)

    def test_a_refused_color_changes_no_file(self):
        self.save_settings(charts=True)
        self.cli("sync")
        before = {path: (self.root / path).read_bytes() for path in self.files()}
        for color, message in (
            ("purpel", 'The "color" must be one color'),
            ("#ffd400", "In light mode"),
        ):
            for command in ("build", "check", "sync"):
                with self.subTest(color=color, command=command):
                    self.save_settings(charts=True, color=color)
                    self.assertIn(message, self.cli(command, rc=2))
                    self.assertEqual(
                        {path: (self.root / path).read_bytes() for path in self.files()}, before
                    )

    def test_files_of_your_own_stay(self):
        (self.root / "data").mkdir()
        own = [self.root / "data" / name for name in ("notes.svg", "fixes-over-time-light.svg")]
        for path in own:
            path.write_text("mine")
        for settings in ({"charts": True}, {}):
            self.save_settings(**settings)
            self.cli("sync")
            self.assertEqual([path.read_text() for path in own], ["mine", "mine"])

    def test_a_file_of_your_own_with_the_name_of_a_picture_is_never_replaced_or_deleted(self):
        (self.root / "data").mkdir()
        own = self.root / OVER_TIME
        own.write_text("mine")
        self.save_settings()
        self.cli("sync")
        self.cli("check")
        self.assertEqual(own.read_text(), "mine")
        before = self.outputs()
        self.save_settings(charts=True)
        self.assertIn(f"non-generated {OVER_TIME}", self.cli("sync", rc=2))
        self.assertEqual(own.read_text(), "mine")
        self.assertEqual(self.outputs(), before)
        self.assertEqual(self.files(), {Path("README.md"), Path("data/records.json"), OVER_TIME})

    def test_a_picture_that_is_a_symbolic_link_is_refused(self):
        self.save_settings(charts=True)
        self.cli("sync")
        elsewhere = self.root / "elsewhere.svg"
        for path in (OVER_TIME, BY_PROJECT):
            with self.subTest(path=path):
                picture = self.root / path
                content = picture.read_bytes() if picture.exists() else None
                picture.unlink(missing_ok=True)
                elsewhere.write_text("mine")
                picture.symlink_to(elsewhere)
                for command in ("sync", "build", "check"):
                    self.assertIn("must not be symbolic links", self.cli(command, rc=2))
                self.assertEqual(elsewhere.read_text(), "mine")
                picture.unlink()
                if content is not None:
                    picture.write_bytes(content)

    def test_a_readme_that_fixlog_did_not_write_keeps_the_pictures_away(self):
        self.save_settings(charts=True)
        (self.root / "README.md").write_text("My own text\n")
        self.cli("sync", rc=2)
        self.assertEqual(self.files(), {Path("README.md")})

    def test_the_list_of_chart_files_has_every_picture(self):
        self.assertEqual(CHART_FILES, (OVER_TIME, BY_PROJECT))


class ManyLogs(unittest.TestCase):
    def test_every_day_of_a_year_can_be_the_day_of_the_check(self):
        config = json.loads((MADE_UP_LOG / "fixlog.json").read_text(encoding="utf-8"))
        records = json.loads((MADE_UP_LOG / "data/records.json").read_text(encoding="utf-8"))
        for months in (None, 1, 12, 61, 1200):
            settings = {} if months is None else {"months": months}
            checked = validated_config({**config, **settings, "charts": True})
            for month in range(1, 13):
                records["checked"] = date(2027, month, 28).isoformat()
                with self.subTest(months=months, month=month):
                    for chart in charts(checked, records):
                        Picture(chart.svg(GITHUB))


if __name__ == "__main__":
    unittest.main()
