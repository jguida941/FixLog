"""A user can set the colors of the charts, in the workflow file or in fixlog.json."""

import itertools
import re
import unittest

from fixlog.model import Problem, picture_colors, validated_config
from fixlog.themes import COLOR_SETTINGS, COLOR_WORDS, THEMES
from tests import test_charts

LEAST_CONTRAST = {"accent": 1.5, "text": 3, "secondary_text": 3}
contrast = test_charts.Themes().contrast


def colors_with(**settings):
    config = {"version": 1, "user": "octo", "repositories": [], "entries": [], "exclude": []}
    return picture_colors(validated_config({**config, **settings}))


def refusal_of(**settings):
    """The message for these settings, or None if they are accepted."""
    try:
        colors_with(**settings)
    except Problem as problem:
        return str(problem)


class OwnColors(unittest.TestCase):
    def test_without_a_color_the_charts_have_the_colors_of_the_theme(self):
        self.assertEqual(colors_with(), THEMES["github"])
        for name, theme in THEMES.items():
            self.assertEqual(colors_with(theme=name), theme)

    def test_a_color_is_for_both_modes_and_two_are_for_light_and_dark(self):
        for text, light, dark in (
            ("#8250df", "#8250df", "#8250df"),
            ("#0a1f44, #ffd400", "#0a1f44", "#ffd400"),
            ("#0a1f44,#ffd400", "#0a1f44", "#ffd400"),
            (" #8250DF ", "#8250df", "#8250df"),
            ("purple", *COLOR_WORDS["purple"]),
            ("Purple", *COLOR_WORDS["purple"]),
            ("blue, yellow", COLOR_WORDS["blue"][0], COLOR_WORDS["yellow"][1]),
            ("#0a1f44, yellow", "#0a1f44", COLOR_WORDS["yellow"][1]),
            ("green, #ffd400", COLOR_WORDS["green"][0], "#ffd400"),
        ):
            with self.subTest(text=text):
                colors = colors_with(color=text)
                self.assertEqual((colors["light"].accent, colors["dark"].accent), (light, dark))

    def test_each_setting_changes_its_own_color_and_no_other(self):
        self.assertEqual(
            COLOR_SETTINGS,
            {
                "color": "accent",
                "background_color": "background",
                "border_color": "border",
                "text_color": "text",
                "secondary_text_color": "secondary_text",
            },
        )
        values = {
            "color": ("#8250df", "#a371f7"),
            "background_color": ("#fff8e7", "#000000"),
            "border_color": ("#111111", "#222222"),
            "text_color": ("#4a2c0a", "#eeeeee"),
            "secondary_text_color": ("#333333", "#dddddd"),
        }
        for count in range(1, len(values) + 1):
            for names in itertools.combinations(values, count):
                for theme_name, theme in THEMES.items():
                    with self.subTest(names=names, theme=theme_name):
                        light, dark = [
                            theme[mode]._replace(
                                **{COLOR_SETTINGS[name]: values[name][position] for name in names}
                            )
                            for position, mode in enumerate(("light", "dark"))
                        ]
                        self.assertEqual(
                            colors_with(
                                theme=theme_name,
                                **{name: ", ".join(values[name]) for name in names},
                            ),
                            {"light": light, "dark": dark},
                        )

    def test_the_words_can_be_read_in_every_theme(self):
        for word, theme_name in itertools.product(COLOR_WORDS, THEMES):
            for mode, colors in colors_with(theme=theme_name, color=word).items():
                with self.subTest(word=word, theme=theme_name, mode=mode):
                    self.assertGreaterEqual(contrast(colors.accent, colors.background), 4.5)

    def test_anything_else_is_refused_with_the_words_and_an_example(self):
        for value in (
            "",
            " ",
            ",",
            "purpel",
            "8250df",
            "#fff",
            "#8250d",
            "#8250dff",
            "#8250df #a371f7",
            "#8250df;",
            "#8250df,",
            ", #8250df",
            "#8250df, #a371f7, #ffffff",
            "blue, purpel, red",
            "#8250dg",
            "#+12345",
            "#1_2345",
            "#0xabcd",
            "# 12345",
            '#8250df"/><script>',
            "#８２５０ｄｆ",
            "rgb(1,2,3)",
            None,
            True,
            8250,
            ["#8250df"],
            ["#8250df", "#a371f7"],
            {"light": "#8250df"},
        ):
            for name in COLOR_SETTINGS:
                with self.subTest(name=name, value=value):
                    self.assertEqual(
                        refusal_of(**{name: value}),
                        f'The "{name}" must be one color, or two with a comma between them: light, then dark. '
                        'A color is a code such as "#8250df", in quotes, or one of these words: '
                        "blue, green, purple, pink, red, orange, yellow, gray.",
                    )

    def test_a_color_that_can_hardly_be_seen_is_refused_with_a_value_that_works(self):
        for settings, name, value in (
            ({"color": "#ffd400"}, "color", "#0969da, #ffd400"),
            ({"color": "#0a1f44"}, "color", "#0a1f44, #4493f8"),
            ({"color": "#0a1f44", "theme": "tokyo-night"}, "color", "#0a1f44, #bb9af7"),
            ({"background_color": "#ffffff"}, "background_color", "#ffffff, #0d1117"),
            ({"background_color": "#000000"}, "text_color", "#f0f6fc, #f0f6fc"),
            ({"background_color": "#334155"}, "background_color", "#ffffff, #334155"),
            ({"text_color": "#ffffff"}, "text_color", "#1f2328, #ffffff"),
            (
                {"background_color": "#334155", "text_color": "#ffffff"},
                "secondary_text_color",
                "#9198a1, #9198a1",
            ),
        ):
            with self.subTest(settings=settings):
                message = refusal_of(**settings)
                self.assertIn(f'Set "{name}" to "{value}", for example', message)
                self.assertIsNone(refusal_of(**{**settings, name: value}))
        self.assertEqual(
            refusal_of(color="#ffd400"),
            'In light mode, the "color" #ffd400 can hardly be seen on the "background_color" #ffffff. '
            'Set "color" to "#0969da, #ffd400", for example. The first color is for light mode, the second for dark.',
        )

    def test_no_mix_of_colors_gives_a_chart_that_cannot_be_read(self):
        """Each mix is accepted if every part can be seen. If not, the value in the message makes it so, if there is one."""
        palette = ("#ffffff", "#000000", "#888888", "#ffd400", "#0a1f44")
        names = ("color", "background_color", "text_color", "secondary_text_color")
        accepted, refused, without_a_value = 0, 0, 0
        for values in itertools.product((None, *palette), repeat=len(names)):
            settings = {name: value for name, value in zip(names, values) if value}
            with self.subTest(settings=settings):
                can_be_seen = all(
                    contrast(
                        settings.get(name, getattr(theme, part)),
                        settings.get("background_color", theme.background),
                    )
                    >= LEAST_CONTRAST[part]
                    for theme in THEMES["github"].values()
                    for name, part in COLOR_SETTINGS.items()
                    if part in LEAST_CONTRAST
                )
                message = refusal_of(**settings)
                self.assertEqual(message is None, can_be_seen)
                if message is None:
                    accepted += 1
                    continue
                refused += 1
                found = re.search(r'Set "(\w+)" to "([^"]+)", for example', message)
                if found:
                    self.assertIsNone(refusal_of(**{**settings, found[1]: found[2]}))
                without_a_value += not found
        self.assertGreater(min(accepted, refused - without_a_value), 20)

    def test_a_color_in_place_of_a_theme_is_told_where_it_belongs(self):
        for value in ("purple", "#8250df", "#8250df, #a371f7"):
            with self.subTest(value=value):
                self.assertEqual(
                    refusal_of(theme=value),
                    'The "theme" must be "github" or "tokyo-night". For a color of your own, set "color".',
                )
