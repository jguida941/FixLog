"""What the charts and the cards have in common: each is an SVG file for light and one for dark."""

from html import escape
from pathlib import Path
import re


def picture_file(name, mode):
    return Path("data", f"{name}-{mode}.svg")


def picture_files(picture, colors):
    """The path and text of the files of a chart or card, in light and in dark."""
    return {picture_file(picture.name, mode): picture.svg(colors[mode]) for mode in colors}


def svg_file(width, height, description, styles, shapes, own_size=None, stretches=False):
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
        *styles,
        "</style>",
        *shapes,
        "</svg>",
    ]
    return "\n".join(lines) + "\n"


def frame(width, height, colors):
    """The background and the border around it."""
    return [
        f'<rect width="{width}" height="{height}" rx="8" fill="{colors.background}"/>',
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
