"""Pieces that notebooks place inside a layout: metric strips, bars and panels.

They take finished values and any Marimo output. They never read or calculate data.
"""

import math
import re
from collections.abc import Mapping
from html import escape

import marimo as mo

from .components import Metric
from .layout import _html
from .linked import Component

COLORS = ("var(--ci-accent, #e2c28d)", "#7fb4ff", "#ffd27a", "#61dfb6")


def markup(value):
    """Plain values as escaped text, and any Marimo output with its identity."""
    if isinstance(value, (str, int, float)):
        return escape(str(value))
    return _html(value)


def metrics(*items, columns=3):
    """A strip of headline numbers.

    Each item is a ``ci.ui.metric`` or ``(label, value)`` or ``(label, value, note)``.
    Values may be Marimo outputs.
    """
    if type(columns) is not int or columns < 1:
        raise ValueError("ci.ui.metrics: columns must be a positive whole number.")
    if not items:
        raise ValueError("ci.ui.metrics needs at least one metric.")
    cells = []
    for n, item in enumerate(items, 1):
        if isinstance(item, Metric):
            item = (item.label, str(item))
        if not isinstance(item, tuple) or len(item) not in (2, 3):
            raise TypeError(
                f"ci.ui.metrics: item {n} is a {type(item).__name__}. "
                "Use ci.ui.metric(...) or (label, value) or (label, value, note)."
            )
        label, value, *note = item
        small = f"<small>{markup(note[0])}</small>" if note else ""
        cells.append(
            f"<dl><dt>{markup(label)}</dt><dd>{markup(value)}</dd>{small}</dl>"
        )
    return Component(
        f'<div class="ci-study-metrics" style="--ci-metric-columns:{columns}">'
        f"{''.join(cells)}</div>"
    )


def _number(value, name):
    """A finite number, or None for a missing one."""
    value = value.item() if hasattr(value, "item") else value
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"ci.ui.bars: {name} has {value!r}. Use finite numbers.")
    return value


def bars(labels, values, *, title="", unit="", note="", colors=None, format="{:,}"):
    """Horizontal bars on one shared scale, with every value written out.

    ``values`` is one sequence, or a mapping of series names to sequences to compare.
    A missing value shows a dash. Negative values extend left of a common zero.
    """
    labels = [str(label) for label in labels]
    named = isinstance(values, Mapping)
    series = {
        str(k): [_number(v, k) for v in column]
        for k, column in (values if named else {"values": values}).items()
    }
    if not series:
        raise ValueError("ci.ui.bars needs at least one series.")
    for name, column in series.items():
        if len(column) != len(labels):
            raise ValueError(
                f"ci.ui.bars: {name} has {len(column)} values for {len(labels)} labels."
            )
    colors = [COLORS[n % len(COLORS)] for n in range(len(series))] if colors is None else list(colors)  # fmt: skip
    if len(colors) != len(series):
        raise ValueError(f"ci.ui.bars: pass {len(series)} colors, one for each series.")
    for color in colors:
        if color not in COLORS and not re.fullmatch("#[0-9a-fA-F]{6}", str(color)):
            raise ValueError(f"ci.ui.bars: {color!r} is not a six-digit hex color.")
    known = [v for column in series.values() for v in column if v is not None]
    low, high = min([0, *known]), max([0, *known])
    span = (high - low) or 1
    rows = []
    for n, label in enumerate(labels):
        marks = []
        for (name, column), color in zip(series.items(), colors, strict=True):
            value = column[n]
            text = "—" if value is None else format.format(value)
            left = 100 * (min(value or 0, 0) - low) / span
            width = 100 * abs(value or 0) / span
            said = f"{name}: {text}" if named else text
            marks.append(
                f'<span class="ci-bar" title="{escape(said)}"><i style="margin-left:{left:.2f}%;'
                f'width:{width:.2f}%;background:{color}"></i></span><b>{escape(text)}</b>'
            )
        rows.append(
            f'<div class="ci-bar-row"><span>{escape(label)}</span>'
            f"<div>{''.join(marks)}</div></div>"
        )
    key = "".join(
        f'<span><i style="background:{color}"></i>{escape(name)}</span>'
        for name, color in zip(series, colors, strict=True)
    )
    head = f"<h3>{markup(title)}</h3>" if title else ""
    if unit:
        head += f"<p>{escape(unit)}</p>"
    if named:
        head += f'<div class="ci-bar-key">{key}</div>'
    body = "".join(rows) or "<p>No values in this range.</p>"
    foot = f"<p>{markup(note)}</p>" if note else ""
    return Component(f'<section class="ci-bars">{head}{body}{foot}</section>')


def panel(title, output, *, actions=(), note="", collapsed=None):
    """Any output under a heading, with controls beside it.

    ``actions`` holds Marimo controls. ``collapsed=True`` or ``False`` lets a reader
    fold the panel, starting closed or open. Folded controls keep their values.
    """
    if collapsed not in (None, True, False):
        raise TypeError("ci.ui.panel: collapsed must be True, False or None.")
    if output is None:
        raise ValueError("ci.ui.panel needs an output; None cannot fill a panel.")
    if isinstance(actions, (str, mo.Html)) or not hasattr(actions, "__iter__"):
        raise TypeError("ci.ui.panel: pass actions as a list of controls.")
    controls = "".join(f"<div>{markup(action)}</div>" for action in actions)
    controls = f'<div class="ci-actions">{controls}</div>' if controls else ""
    foot = f'<p class="ci-panel-note">{markup(note)}</p>' if note else ""
    body = f'<div class="ci-panel-body">{markup(output)}</div>{foot}'
    if collapsed is None:
        return Component(
            '<section class="ci-panel"><header class="ci-panel-head">'
            f"<h3>{markup(title)}</h3>{controls}</header>{body}</section>"
        )
    # Controls inside a summary would also fold the panel, so they go below it.
    return Component(
        f'<details class="ci-panel"{"" if collapsed else " open"}>'
        f"<summary>{markup(title)}</summary>{controls}{body}</details>"
    )
