"""The pictures of a log with "layout": "cards": one for each listed fix, and one for each button at its bottom edge.

This file only draws. What stands on a card comes from render.py, and the colors come from themes.py.
"""

import itertools
import re
from typing import NamedTuple
import unicodedata

from .model import MONTH_NAMES, ref_parts
from .pictures import picture_file, svg_file, text
from .themes import card_colors

# The README puts a card's pictures in a box of GitHub's own, whose edge adds 5 pixels on each side.
WIDTH, MARGIN, BOX_EDGE = 390, 14, 5
UPPER_HEIGHT, BUTTON_HEIGHT = 88, 30
MOST_BUTTONS_IN_A_ROW = 3
TITLE_SIZE, SMALL_SIZE = 15, 12
# The README sets the cards like words of a text. This picture shows nothing. It keeps neighbors 12 pixels apart.
GAP_FILE = picture_file("card-gap")
GAP = '<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"/>\n'
# The names of the files of all cards. Those of earlier versions end with "-light.svg" or "-dark.svg".
CARD_FILE_PATTERN = "card-*.svg"

# The fonts of GitHub's own pages.
FONTS = [
    'text { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Noto Sans", Helvetica, Arial, '
    f"sans-serif; font-size: {SMALL_SIZE}px }}",
    ".project, .button { font-weight: 600 }",
    f".title {{ font-size: {TITLE_SIZE}px; font-weight: 600 }}",
]


def card_name(issue_or_change):
    """The name of a card's file without its ending, such as "card-owner.repo.issue-6". No two cards share it.

    The first dot ends the owner, because an owner's name has none.
    """
    repository, kind, number_or_sha = ref_parts(issue_or_change)
    kind_of_ref = {"#": "issue", "!": "pull", "@": "commit"}[kind]
    return f"card-{repository.replace('/', '.')}.{kind_of_ref}-{number_or_sha}"


class Button(NamedTuple):
    """A link at the bottom edge of a card. Its picture depends on its label and on its place in the row, from 1 on."""

    label: str
    url: str
    place: int
    buttons_in_row: int

    @property
    def name(self):
        """The name of its file without the ending. Buttons that look the same share it, also those of different cards.

        A card's own name has a dot in it, so it is never one of these.
        """
        label = re.sub("[^a-z0-9]+", "-", self.label.lower())
        return f"card-button-{label}-{self.place}-of-{self.buttons_in_row}"

    @property
    def shown_width(self):
        """The part of the card's width, so that a row of buttons ends where the card ends, also on a phone."""
        return f"{100 / self.buttons_in_row:.4g}%"

    @property
    def description(self):
        return self.label

    def svg(self, colors):
        width = WIDTH // self.buttons_in_row
        left = MARGIN if self.place == 1 else 0
        right = width - (MARGIN if self.place == self.buttons_in_row else 0)
        return svg_file(
            width,
            BUTTON_HEIGHT,
            self.description,
            FONTS,
            colors,
            [
                background(width, BUTTON_HEIGHT),
                f'<path class="line" d="M{left} 0.5H{right}"/>',
                *(['<path class="line" d="M0.5 9V25"/>'] if self.place > 1 else []),
                text("button", (left + right) / 2, 21.5, self.label, anchor="middle"),
            ],
            # The box is as wide as its widest row. With their full size, the buttons could widen it a little.
            own_size=(width / 2, BUTTON_HEIGHT / 2),
            stretches=True,
        )


class Card(NamedTuple):
    """One fix as a card: a picture that opens the problem, and a button for each of its links.

    A link is a label and an address. Without any, the state says at the same place what is still missing.
    """

    issue_or_change: str
    project: str
    date: str
    title: str
    state: str
    links: tuple

    shown_width = WIDTH

    @property
    def name(self):
        return card_name(self.issue_or_change)

    @property
    def shown_date(self):
        year, month, day = map(int, self.date.split("-"))
        return f"{MONTH_NAMES[month - 1]} {day}, {year}"

    @property
    def description(self):
        state = "" if self.links else f" ({self.state})"
        return f"{self.project}, {self.shown_date}: {self.title}{state}"

    @property
    def button_rows(self):
        """The buttons in rows of about the same length."""
        count = len(self.links)
        row_count = -(-count // MOST_BUTTONS_IN_A_ROW)
        rows = [
            self.links[count * index // row_count : count * (index + 1) // row_count]
            for index in range(row_count)
        ]
        return [
            [Button(label, url, place, len(row)) for place, (label, url) in enumerate(row, 1)]
            for row in rows
        ]

    @property
    def height(self):
        """The height of the whole card with its buttons and the edge of the box."""
        return UPPER_HEIGHT + BUTTON_HEIGHT * max(1, len(self.button_rows)) + 2 * BOX_EDGE

    def svg(self, colors):
        room = WIDTH - 2 * MARGIN
        project_room = room - estimated_width(self.shown_date, SMALL_SIZE) - 12
        title_lines = two_lines(self.title, TITLE_SIZE, room)
        first_baseline = 59 if len(title_lines) == 1 else 49
        shapes = [
            text("project", MARGIN, 21, shortened(self.project, SMALL_SIZE, project_room)),
            text("date", WIDTH - MARGIN, 21, self.shown_date, anchor="end"),
            *(
                text("title", MARGIN, first_baseline + 20 * index, line)
                for index, line in enumerate(title_lines)
            ),
        ]
        height = UPPER_HEIGHT
        if not self.links:
            # Every card with one row of buttons or none is equally high.
            height += BUTTON_HEIGHT
            shapes.append(text("state", MARGIN, 102, shortened(self.state, SMALL_SIZE, room)))
        shapes.insert(0, background(WIDTH, height))
        return svg_file(WIDTH, height, self.description, FONTS, colors, shapes, stretches=True)


def background(width, height):
    """It has the color of GitHub's box around it, so nobody sees where the picture ends."""
    return f'<rect class="background" width="{width}" height="{height}"/>'


def card_files(cards, colors):
    """The path and text of the files of all cards. The colors are those of the charts."""
    if not cards:
        return {}
    pictures = [
        picture for card in cards for picture in (card, *itertools.chain(*card.button_rows))
    ]
    colors = card_colors(colors)
    return {
        GAP_FILE: GAP,
        **{picture_file(picture.name): picture.svg(colors) for picture in pictures},
    }


def two_lines(title, size, room):
    """The title on one or two lines. It breaks at a space if there is one, and "…" stands for what doesn't fit."""
    letters = whole_letters(title)
    count = fitting_count(letters, size, room)
    if count == len(letters):
        return [title]
    spaces = [index for index, letter in enumerate(letters[: count + 1]) if letter == " "]
    end = spaces[-1] if spaces else count
    rest = "".join(letters[end:]).strip()
    return ["".join(letters[:end]).rstrip(), shortened(rest, size, room)]


def shortened(words, size, room):
    """As many of the letters as fit, with "…" for the others."""
    letters = whole_letters(words)
    if fitting_count(letters, size, room) == len(letters):
        return words
    count = fitting_count(letters, size, room - estimated_width("…", size))
    return "".join(letters[:count]).rstrip() + "…"


def fitting_count(letters, size, room):
    """How many of the letters fit, from the first one on."""
    for index, letter in enumerate(letters):
        room -= estimated_width(letter, size)
        if room < 0:
            return index
    return len(letters)


def whole_letters(words):
    """The words in pieces that a reader sees as one letter: with its accents, or an emoji with its skin tone."""
    letters = []
    for character in words:
        if letters and (
            unicodedata.category(character).startswith("M")
            or "\U0001f3fb" <= character <= "\U0001f3ff"
            or (is_half_a_flag(character) and is_half_a_flag(letters[-1]))
        ):
            letters[-1] += character
        else:
            letters.append(character)
    return letters


def is_half_a_flag(letter):
    """Two of these letters after each other are shown as the flag of a country."""
    return len(letter) == 1 and "\U0001f1e6" <= letter <= "\U0001f1ff"


def estimated_width(words, size):
    """About how many pixels the words take in the usual fonts in semibold, rather too many than too few."""
    return size * sum(map(width_in_ems, words))


def width_in_ems(character):
    category = unicodedata.category(character)
    # An accent stands above or below its letter. The vowel signs of Hindi and other scripts (Mc) stand beside it.
    if category in ("Mn", "Me"):
        return 0
    # An emoji, or a character that is too new for this Python and may be one.
    if category in ("So", "Cn"):
        return 1.4
    if unicodedata.east_asian_width(character) in "WF":
        return 1
    if character in "ijlI.,:;'|! ":
        return 0.31
    if character in 'frt()[]{}/\\-"`*':
        return 0.44
    if character in "mwMW@%&":
        return 1
    if character.isupper() or character in "#+=<>~_":
        return 0.71
    return 0.61 if character.isascii() else 0.75
