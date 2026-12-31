"""The pictures in the README of a log with "charts": its fixes over time and by project.

This file only draws. Which fixes count comes from render.py, and the colors come from themes.py.
"""

from collections import Counter
from html import escape
from pathlib import Path
from typing import NamedTuple

from .model import MONTH_NAMES, month_from_number, month_number
from .themes import THEMES

# A picture that a later version doesn't draw any more keeps its name here, so that a log's old files are still removed.
CHART_NAMES = ("fixes-over-time", "fixes-by-project")

WIDTH, HEIGHT, MARGIN = 400, 240, 20
PLOT_WIDTH = WIDTH - 2 * MARGIN
# The bars of the fixes over time stand on the baseline, and the highest one ends at the top.
TOP, BASELINE = 64, 190
MOST_MONTHS = MOST_YEARS = 60
MOST_PROJECTS = 5
# At this length, the name of a project in the widest usual fixed-width font still ends inside the picture.
NAME_LINE_LENGTH = 48


def chart_file(name, mode):
    return Path("data", f"{name}-{mode}.svg")


CHART_FILES = tuple(chart_file(name, mode) for name in CHART_NAMES for mode in ("light", "dark"))


class Chart(NamedTuple):
    """A picture without its colors. The description says in words what the picture shows."""

    name: str
    title: str
    total: str
    description: str
    shapes: list
    height: int = HEIGHT

    def svg(self, colors):
        lines = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{self.height}" '
            f'viewBox="0 0 {WIDTH} {self.height}" role="img">',
            f"<title>{escape(self.description)}</title>",
            "<style>",
            'text { font-family: system-ui, -apple-system, "Segoe UI", Helvetica, Arial, sans-serif; '
            f"font-size: 12px; fill: {colors.secondary_text} }}",
            f".title {{ font-size: 15px; font-weight: 600; fill: {colors.text} }}",
            ".name { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; "
            f"fill: {colors.text} }}",
            f".number {{ fill: {colors.text} }}",
            f".bar {{ fill: {colors.bars} }}",
            f".line {{ fill: none; stroke: {colors.border} }}",
            "</style>",
            f'<rect width="{WIDTH}" height="{self.height}" rx="8" fill="{colors.background}"/>',
            f'<rect class="line" x="0.5" y="0.5" width="{WIDTH - 1}" height="{self.height - 1}" rx="7.5"/>',
            text("title", MARGIN, 31, self.title),
            text("total", WIDTH - MARGIN, 31, self.total, anchor="end"),
            *self.shapes,
            "</svg>",
        ]
        return "\n".join(lines) + "\n"

    def files(self, theme):
        """The path and text of the picture's file in each mode of the theme."""
        return {
            chart_file(self.name, mode): self.svg(colors) for mode, colors in THEMES[theme].items()
        }


def text(kind, x, y, words, anchor="start"):
    return f'<text class="{kind}" x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}">{escape(words)}</text>'


def bar(x, y, width, height):
    return (
        f'<rect class="bar" x="{x:.1f}" y="{y:.1f}" width="{width:.1f}" height="{height:.1f}" '
        'rx="2"/>'
    )


def counted(number, singular, plural):
    return f"{number} {singular if number == 1 else plural}"


def fixes_over_time_chart(fixes_by_month, first_listed_month, last_month):
    """A column for each month up to the last one, or for each year if the months are too many.

    The first one is the first listed month, or without it the month of the first fix. Fixes from after the last column
    share one of their own, and so do those from before the first one.
    """
    first_month = min(first_listed_month or min(fixes_by_month), last_month)
    periods = months_or_years(first_month, last_month)
    month_or_year, length = ("month", 7) if periods[-1] == last_month else ("year", 4)
    fixes_by_period = Counter()
    for month, count in fixes_by_month.items():
        fixes_by_period[month[:length]] += count
    columns = [(period, fixes_by_period[period]) for period in periods]
    before = sum(count for period, count in fixes_by_period.items() if period < periods[0])
    later = sum(count for period, count in fixes_by_period.items() if period > periods[-1])
    if before:
        columns.insert(0, (f"before {periods[0]}", before))
    if later:
        columns.append(("later", later))
    total = counted(sum(fixes_by_month.values()), "fix", "fixes")
    numbers = ", ".join(f"{name}: {count}" for name, count in columns if count)
    return Chart(
        name="fixes-over-time",
        title=f"Fixes by {month_or_year}",
        total=total,
        description=f"{total} by {month_or_year}, {periods[0]} to {periods[-1]}. {numbers}.",
        shapes=column_shapes(columns, month_or_year),
    )


def months_or_years(first_month, last_month):
    """Each month from the first to the last one. For more than 60 months, each year instead, the last 60 at most."""
    first, last = month_number(first_month), month_number(last_month)
    if last - first < MOST_MONTHS:
        return [month_from_number(number) for number in range(first, last + 1)]
    first_year, last_year = int(first_month[:4]), int(last_month[:4])
    first_year = max(first_year, last_year - MOST_YEARS + 1)
    return [f"{year:04}" for year in range(first_year, last_year + 1)]


def column_shapes(columns, month_or_year):
    """A bar for each column with its number of fixes above, and the names of the columns below."""
    slot = PLOT_WIDTH / len(columns)
    width = min(24, 0.7 * slot)
    most = max(count for _, count in columns)
    shapes = [f'<path class="line" d="M{MARGIN} {BASELINE + 0.5}H{WIDTH - MARGIN}"/>']
    numbers = []
    for index, (_, count) in enumerate(columns):
        if count:
            center = MARGIN + (index + 0.5) * slot
            height = max(2, (BASELINE - TOP) * count / most)
            shapes.append(bar(center - width / 2, BASELINE - height, width, height))
            numbers.append((center, BASELINE - height - 5, str(count)))
    if len(without_touching(numbers)) < len(numbers):
        numbers = [max(numbers, key=lambda number: int(number[2]))]
    shapes += [text("number", *number, anchor="middle") for number in numbers]
    names = [name for name, _ in columns]
    rows = month_labels(names, slot) if month_or_year == "month" else [year_labels(names, slot)]
    for y, labels in zip((BASELINE + 17, BASELINE + 33), rows):
        labels = [(MARGIN + (index + 0.5) * slot, y, words) for index, words in labels]
        shapes += [text("label", *label, anchor="middle") for label in without_touching(labels)]
    return shapes


def month_labels(names, slot):
    """The months and, in a row of their own, the years. A year stands below its January or below the first column.

    If the months don't all fit, they are every second, third or sixth one, counted from January. They come last one
    first, because the last column has to have a name.
    """
    step = next(step for step in (1, 2, 3, 6) if step * slot >= 25)
    months, years = [], []
    for index, name in enumerate(names):
        if name == "later":
            months.append((index, name))
            continue
        year, month = map(int, name.split("-"))
        if (month - 1) % step == 0 or index in (0, len(names) - 1):
            months.append((index, MONTH_NAMES[month - 1]))
        if month == 1 or index == 0:
            years.append((index, f"{year:04}"))
    return months[::-1], years[::-1]


def year_labels(names, slot):
    """The years. If they don't all fit, they are every second, fifth or tenth one.

    Those that matter most come first: the columns for what is before or after all years, and then the last year.
    """
    step = next(step for step in (1, 2, 5, 10) if step * slot >= 32)
    labels = [
        (index, name.replace("before ", "<"))
        for index, name in enumerate(names)
        if index in (0, len(names) - 1) or not name.isdecimal() or int(name) % step == 0
    ]
    return sorted(reversed(labels), key=lambda label: names[label[0]].isdecimal())


def without_touching(labels):
    """The labels of a row, most important first, without those that would touch a more important one."""
    placed = []
    for x, y, words in labels:
        if all(
            abs(x - other_x) >= 3.5 * (len(words) + len(other_words)) + 4
            for other_x, _, other_words in placed
        ):
            placed.append((x, y, words))
    return sorted(placed)


def fixes_by_project_chart(fixes_by_project):
    """A bar for each of the five projects with most fixes, and one line for all the others."""
    projects = sorted(fixes_by_project.items(), key=lambda item: (-item[1], item[0]))
    shown, others = projects[:MOST_PROJECTS], projects[MOST_PROJECTS:]
    most = shown[0][1]
    longest_bar = PLOT_WIDTH - 8 - 8 * len(str(most))
    shapes, y = [], 43
    for name, count in shown:
        for start in range(0, len(name), NAME_LINE_LENGTH):
            y += 14
            shapes.append(text("name", MARGIN, y, name[start : start + NAME_LINE_LENGTH]))
        length = max(2, longest_bar * count / most)
        shapes.append(bar(MARGIN, y + 6, length, 8))
        shapes.append(text("number", MARGIN + length + 6, y + 14, str(count)))
        y += 20
    listed = [f"{name}: {count}" for name, count in shown]
    if others:
        others_line = (
            f"and {counted(len(others), 'more project', 'more projects')} "
            f"with {counted(sum(count for _, count in others), 'fix', 'fixes')}"
        )
        y += 14
        shapes.append(text("others", MARGIN, y, others_line))
        listed.append(others_line)
    total = counted(sum(fixes_by_project.values()), "fix", "fixes")
    return Chart(
        name="fixes-by-project",
        title="Fixes by project",
        total=counted(len(projects), "project", "projects"),
        description=f"{total} by project. {', '.join(listed)}.",
        shapes=shapes,
        height=max(HEIGHT, y + 13),
    )
