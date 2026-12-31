"""The pictures of a log with "layout": "cards": one for each listed fix.

This file only draws. What stands on a card comes from render.py, and the colors come from themes.py.
"""

from typing import NamedTuple
import unicodedata

from .model import MONTH_NAMES, ref_parts
from .pictures import frame, svg_file, text
from .themes import LEAST_CONTRASTS, contrast

WIDTH, HEIGHT, MARGIN = 400, 120, 18
# The README sets the cards like words of a text. This much room in each file keeps neighbors 12 pixels apart.
ROOM_ON_THE_RIGHT, ROOM_BELOW = 8, 5
TITLE_SIZE, SMALL_SIZE = 15, 12
# These start and end the names of the files of all cards.
CARD_FILE_PATTERNS = ("card-*-light.svg", "card-*-dark.svg")


def card_name(issue_or_change):
    """The start of the names of a card's files, such as "card-owner.repo.issue-6". No two cards share it.

    The first dot ends the owner, because an owner's name has none.
    """
    repository, kind, number_or_sha = ref_parts(issue_or_change)
    kind_of_ref = {"#": "issue", "!": "pull", "@": "commit"}[kind]
    return f"card-{repository.replace('/', '.')}.{kind_of_ref}-{number_or_sha}"


class Card(NamedTuple):
    """The picture of one fix without its colors. Its last line says which change it was, or what is still missing."""

    issue_or_change: str
    project: str
    date: str
    title: str
    last_line: str

    width = WIDTH + ROOM_ON_THE_RIGHT

    @property
    def name(self):
        return card_name(self.issue_or_change)

    @property
    def shown_date(self):
        year, month, day = map(int, self.date.split("-"))
        return f"{MONTH_NAMES[month - 1]} {day}, {year}"

    @property
    def description(self):
        return f"{self.project}, {self.shown_date}: {self.title} ({self.last_line})"

    def svg(self, colors):
        # The color of the bars in the charts may be too pale for text.
        project_color = (
            colors.accent
            if contrast(colors.accent, colors.background) >= LEAST_CONTRASTS["text"]
            else colors.text
        )
        room = WIDTH - 2 * MARGIN
        project_room = room - estimated_width(self.shown_date, SMALL_SIZE) - 12
        title_lines = two_lines(self.title, TITLE_SIZE, room)
        first_baseline = 64 if len(title_lines) == 1 else 54
        return svg_file(
            self.width,
            HEIGHT + ROOM_BELOW,
            self.description,
            [
                # These are the fonts of GitHub's own pages.
                'text { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Noto Sans", Helvetica, Arial, '
                f"sans-serif; font-size: {SMALL_SIZE}px; fill: {colors.secondary_text} }}",
                f".project {{ font-weight: 600; fill: {project_color} }}",
                f".title {{ font-size: {TITLE_SIZE}px; font-weight: 600; fill: {colors.text} }}",
                f".line {{ fill: none; stroke: {colors.border} }}",
            ],
            [
                *frame(WIDTH, HEIGHT, colors),
                text("project", MARGIN, 26, shortened(self.project, SMALL_SIZE, project_room)),
                text("date", WIDTH - MARGIN, 26, self.shown_date, anchor="end"),
                *(
                    text("title", MARGIN, first_baseline + 20 * index, line)
                    for index, line in enumerate(title_lines)
                ),
                text("last", MARGIN, 103, shortened(self.last_line, SMALL_SIZE, room)),
            ],
        )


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
