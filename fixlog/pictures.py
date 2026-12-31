"""What the charts and the cards have in common: each is an SVG file with its colors for light and for dark.

The README shows it with <img>. A browser then tells the picture whether the place around it is light or dark, and
GitHub sets that for its pages by the reader's own GitHub setting. With <picture>, the README would choose between two
files itself, and it only knows the setting of the computer. Safari tells a picture the setting of the computer too, so
every picture has a background of its own and can be read on a page of the other kind.
"""

from html import escape
from pathlib import Path
import re


def picture_file(name):
    return Path("data", f"{name}.svg")


def svg_file(width, height, description, fonts, colors, shapes, own_size=None, stretches=False):
    """The text of the file. The description says in words what the picture shows.

    A picture that stretches fills the place it gets. Any other keeps its proportions there.
    """
    own_width, own_height = own_size or (width, height)
    stretching = ' preserveAspectRatio="none"' if stretches else ""
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{own_width:g}" height="{own_height:g}" '
        f'viewBox="0 0 {width} {height}"{stretching} role="img">',
        f"<title>{escaped_words(description)}</title>",
        "<style>",
        *fonts,
        *color_styles(colors["light"]),
        "@media (prefers-color-scheme: dark) {",
        *color_styles(colors["dark"]),
        "}",
        "</style>",
        *shapes,
        "</svg>",
    ]
    return "\n".join(lines) + "\n"


def color_styles(colors):
    """The color of each class of shapes. A text without one of these classes has the secondary color."""
    return [
        f"text {{ fill: {colors.secondary_text} }}",
        f".title, .name, .number {{ fill: {colors.text} }}",
        f".bar, .project, .button {{ fill: {colors.accent} }}",
        f".line {{ fill: none; stroke: {colors.border} }}",
        f".background {{ fill: {colors.background} }}",
    ]


def frame(width, height):
    """The background and the border around it."""
    return [
        f'<rect class="background" width="{width}" height="{height}" rx="8"/>',
        f'<rect class="line" x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="7.5"/>',
    ]


def text(kind, x, y, words, anchor="start"):
    return (
        f'<text class="{kind}" x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}">'
        f"{escaped_words(words)}</text>"
    )


def escaped_words(words):
    """The words for an SVG file. An XML file can't hold the characters U+FFFE and U+FFFF, not even escaped."""
    return escape(re.sub("[\ufffe\uffff]", "\ufffd", words))
