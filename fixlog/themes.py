"""The colors of the charts.

To add a theme, copy one of these under a new name and change its colors. Its name is then a value of the setting
"theme", and the tests check that its text and bars can be read on its background.
"""

from typing import NamedTuple


class Colors(NamedTuple):
    background: str
    border: str
    text: str
    secondary_text: str
    bars: str


# A reader of the README sees the light or the dark colors, as set for their GitHub account.
THEMES = {
    "github": {
        "light": Colors(
            background="#ffffff",
            border="#d1d9e0",
            text="#1f2328",
            secondary_text="#59636e",
            bars="#0969da",
        ),
        "dark": Colors(
            background="#0d1117",
            border="#3d444d",
            text="#f0f6fc",
            secondary_text="#9198a1",
            bars="#4493f8",
        ),
    },
    "tokyo-night": {
        "light": Colors(
            background="#f7f8fd",
            border="#cbd0e6",
            text="#343b58",
            secondary_text="#5a638c",
            bars="#7847bd",
        ),
        "dark": Colors(
            background="#1a1b26",
            border="#3b4261",
            text="#c0caf5",
            secondary_text="#9aa5ce",
            bars="#bb9af7",
        ),
    },
}
