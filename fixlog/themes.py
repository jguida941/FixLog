"""The colors of the charts and the cards. The accent colors the bars of a chart, and the project and buttons of a card.

A log can change single colors with the settings in COLOR_SETTINGS. To add a theme, copy one of these under a new name
and change its colors. Its name is then a value of the setting "theme", and the tests check that its text and accent
can be read on its background.
"""

import re
from typing import NamedTuple


class Colors(NamedTuple):
    background: str
    border: str
    text: str
    secondary_text: str
    accent: str


# Each picture has the light and the dark colors in it, and pictures.py says which ones a reader sees.
THEMES = {
    "github": {
        "light": Colors(
            background="#ffffff",
            border="#d1d9e0",
            text="#1f2328",
            secondary_text="#59636e",
            accent="#0969da",
        ),
        "dark": Colors(
            background="#0d1117",
            border="#3d444d",
            text="#f0f6fc",
            secondary_text="#9198a1",
            accent="#4493f8",
        ),
    },
    "tokyo-night": {
        "light": Colors(
            background="#f7f8fd",
            border="#cbd0e6",
            text="#343b58",
            secondary_text="#5a638c",
            accent="#7847bd",
        ),
        "dark": Colors(
            background="#1a1b26",
            border="#3b4261",
            text="#c0caf5",
            secondary_text="#9aa5ce",
            accent="#bb9af7",
        ),
    },
}

# A card stands in a box that GitHub draws. These are the backgrounds of that box, and so of the card too.
CARD_BACKGROUNDS = {"light": "#f6f8fa", "dark": "#151b23"}

# Each setting for a color, and the color of the theme that it replaces. A message proposes the first one that helps,
# so the background stands last: whoever chose one wants to keep it.
COLOR_SETTINGS = {
    "color": "accent",
    "text_color": "text",
    "secondary_text_color": "secondary_text",
    "border_color": "border",
    "background_color": "background",
}

# The colors that a setting can name with a word, for light and for dark. They can be read in every theme.
COLOR_WORDS = {
    "blue": ("#0969da", "#4493f8"),
    "green": ("#1a7f37", "#3fb950"),
    "purple": ("#8250df", "#a371f7"),
    "pink": ("#bf3989", "#db61a2"),
    "red": ("#cf222e", "#f85149"),
    "orange": ("#bc4c00", "#db6d28"),
    "yellow": ("#9a6700", "#d29922"),
    "gray": ("#59636e", "#9198a1"),
}

# Below these contrasts with the background, a part of a picture can hardly be seen.
LEAST_CONTRASTS = {"accent": 1.5, "text": 3, "secondary_text": 3}


def light_and_dark(value):
    """The colors for light and dark in the value of a setting, or None if it isn't one color or two."""
    names = [name.strip() for name in value.lower().split(",")] if isinstance(value, str) else []
    pairs = [COLOR_WORDS.get(name, (name, name)) for name in names]
    if len(pairs) not in (1, 2):
        return None
    colors = pairs[0][0], pairs[-1][1]
    return colors if all(re.fullmatch("#[0-9a-f]{6}", color) for color in colors) else None


def luminance(color):
    """The relative luminance that WCAG 2 defines, from 0 for black to 1 for white."""
    parts = [int(color[start : start + 2], 16) / 255 for start in (1, 3, 5)]
    red, green, blue = [
        part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4 for part in parts
    ]
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(color, background):
    """The contrast that WCAG 2 defines, from 1 for the same color to 21 for black on white."""
    darker, lighter = sorted(map(luminance, (color, background)))
    return (lighter + 0.05) / (darker + 0.05)


def hidden_part(colors):
    """The first part of a picture that can hardly be seen in these colors, or None."""
    for part, least in LEAST_CONTRASTS.items():
        if contrast(getattr(colors, part), colors.background) < least:
            return part
    return None


def card_colors(colors):
    """The colors of the cards in light and in dark, made from those of the charts.

    The background is that of GitHub's box around the card. A text that can't be read on it has its color from the theme
    "github", and an accent that is too pale for text has the color of the text.
    """
    on_cards = {}
    for mode, background in CARD_BACKGROUNDS.items():
        chosen, github = colors[mode], THEMES["github"][mode]
        text = readable(chosen.text, github.text, background)
        on_cards[mode] = Colors(
            background=background,
            border=chosen.border,
            text=text,
            secondary_text=readable(chosen.secondary_text, github.secondary_text, background),
            accent=readable(chosen.accent, text, background),
        )
    return on_cards


def readable(color, otherwise, background):
    return color if contrast(color, background) >= LEAST_CONTRASTS["text"] else otherwise


def setting_that_shows_all(colors, theme):
    """A setting and its value for light and dark with which no part is hidden, or None if one setting isn't enough.

    It keeps the user's color where that one works. Otherwise it takes the theme's color for the same mode, or else the
    one for the other mode.
    """
    for name, part in COLOR_SETTINGS.items():
        value = [
            next(
                (
                    getattr(source, part)
                    for source in (colors[mode], theme[mode], *theme.values())
                    if not hidden_part(colors[mode]._replace(**{part: getattr(source, part)}))
                ),
                None,
            )
            for mode in colors
        ]
        if all(value):
            return name, ", ".join(value)
    return None
