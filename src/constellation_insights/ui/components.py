"""Components shared by manifest declarations and notebook cells."""

import math
import numbers
import re
from collections.abc import Mapping
from dataclasses import dataclass
from html import escape

import numpy as np

# The first follows the study's accent.
COLORS = ("var(--ci-accent, #e2c28d)", "#7fb4ff", "#ffd27a", "#61dfb6")


def series_colors(caller, colors, count):
    """One color for each series: the defaults, one hex color, or a list of them."""
    if colors is None:
        return [COLORS[n % len(COLORS)] for n in range(count)]
    colors = [colors] if isinstance(colors, str) else list(colors)
    if len(colors) != count:
        raise ValueError(f"{caller}: pass {count} colors, one for each series.")
    for color in colors:
        if not re.fullmatch("#[0-9a-fA-F]{6}", str(color)):
            raise ValueError(f"{caller}: {color!r} is not a six-digit hex color.")
    return colors


def _table(data):
    """Use the same column interface for notebook data and unit-aware selections."""
    if isinstance(data, Mapping):
        if any(isinstance(column, (str, bytes)) for column in data.values()):
            raise ValueError("Each column must be a sequence of measurements")
        try:
            sizes = {len(column) for column in data.values()}
        except TypeError as exc:
            raise ValueError("Each column must be a sequence") from exc
        if len(sizes) > 1:
            raise ValueError("Columns must have the same length")
        return data, None, next(iter(sizes), 0)
    if hasattr(data, "columns"):
        return data, None, len(data)
    if hasattr(data, "rows") and isinstance(getattr(data, "units", None), Mapping):
        return data.rows, data.units, len(data.rows)
    raise TypeError("Expected a mapping of columns, a data frame or a selection")


def _values(rows, field):
    if field is None or field not in rows:
        raise ValueError(f"Unknown measurement {field!r}")
    values = np.asarray(rows[field])
    if values.dtype.kind == "O" and all(
        v is None or (isinstance(v, numbers.Real) and not isinstance(v, bool))
        for v in values.flat
    ):
        values = values.astype(float)  # None becomes NaN
    if values.ndim != 1 or (values.size and values.dtype.kind not in "iuf"):
        raise ValueError(f"Expected a single numeric column for {field!r}")
    return values


@dataclass(frozen=True)
class Metric:
    label: str
    text: str
    unit: str

    def __str__(self):
        return f"{self.text} {self.unit}".strip()

    def _repr_html_(self):
        return f"<dl><dt>{escape(self.label)}</dt><dd>{escape(str(self))}</dd></dl>"


def metric(data, *, id, label, stat, field=None, unit=""):
    """Count rows or summarize one numeric column in a mapping, frame or selection.

    A plain table uses the supplied display unit. A selection checks that unit
    against its own measurement metadata.
    """
    rows, units, size = _table(data)
    if stat == "count" and field is None and not unit:
        return Metric(label, f"{size:,}", "")
    summaries = {"median": np.median, "max": np.max, "min": np.min}
    if stat not in summaries:
        raise ValueError(f"Unsupported metric {id}: {stat}")
    if units is not None and (field not in units or units[field] != unit):
        raise ValueError(f"Check field and unit for {id}: {field} ({unit})")
    values = _values(rows, field)
    if values.dtype.kind == "f":
        values = values[~np.isnan(values)]
    value = summaries[stat](values) if values.size else math.nan
    if not math.isfinite(value):
        return Metric(label, "Unavailable", "")
    return Metric(label, f"{value:,.6g}", unit)


@dataclass(frozen=True)
class Histogram:
    id: str
    title: str
    counts: tuple[int, ...]
    edges: tuple[float, ...]
    xscale: str
    missing: int = 0
    color: str | None = None

    def _repr_html_(self):
        title = escape(self.title)
        note = (
            f"<p>Missing values not shown: {self.missing:,}.</p>"
            if self.missing
            else ""
        )
        if not self.counts:
            return (
                f'<div class="ci-hist"><h2>{title}</h2>'
                f"<p>No measurements in this window.</p>{note}</div>"
            )
        style = f' style="color:{self.color}"' if self.color else ""
        step = 640 / len(self.counts)
        peak = max(self.counts)
        bars = []
        for i, count in enumerate(self.counts):
            height = 158 * count / peak
            low, high = self.edges[i : i + 2]
            bars.append(
                f'<rect x="{i * step}" y="{184 - height}" width="{step - 2}" height="{height}" fill="currentColor">'
                f"<title>{low:.4g} to {high:.4g} · {count:,}</title></rect>"
                f'<text x="{(i + 0.5) * step}" y="{178 - height}" text-anchor="middle">{count}</text>'
            )
        return f"""<div class="ci-hist"><h2>{title}</h2>
        <svg class="ci-histogram" viewBox="0 0 640 212" role="img" aria-label="{title}, {self.xscale} scale" width="100%"{style}>
        <g font-size="11" fill="currentColor">{"".join(bars)}
        <text y="205">{self.edges[0]:.4g}</text>
        <text y="205" x="320" text-anchor="middle">{self.xscale} scale</text>
        <text y="205" x="640" text-anchor="end">{self.edges[-1]:.4g}</text></g></svg>{note}</div>"""


def hist(data, *, id, title, x, bin, xscale="linear", color=None):
    """Bin a column from a mapping, frame or selection. Log widths are in decades.

    Missing values are left out, and the chart says how many.
    """
    if color is not None:
        series_colors("ci.ui.hist", color, 1)
    rows, units, _ = _table(data)
    if units is not None and x not in units:
        raise ValueError(f"Unknown measurement {x!r}")
    if xscale not in ("linear", "log") or not math.isfinite(bin) or bin <= 0:
        raise ValueError("Use linear or log scale and a positive finite bin width")
    values = _values(rows, x)
    size = len(values)
    if values.dtype.kind == "f":
        values = values[~np.isnan(values)]
    missing = size - len(values)
    if not len(values):
        return Histogram(id, title, (), (), xscale, missing, color)
    if not np.isfinite(values).all() or (xscale == "log" and (values <= 0).any()):
        raise ValueError(f"Invalid {x} values for a {xscale} histogram")
    if xscale == "log":
        values = np.log10(values)
    minimum = values.min()
    first = math.floor(minimum / bin)
    stop = math.floor(values.max() / bin) + 1
    if stop - first > 32:
        raise ValueError("Choose a wider bin for at most 32 bars")
    edges = np.arange(first, stop + 1) * bin
    # For fractional widths, 17 * 0.1 can round just above a minimum of 1.7.
    edges[0] = min(edges[0], minimum)
    counts, _ = np.histogram(values, edges)
    labels = 10.0**edges if xscale == "log" else edges
    return Histogram(
        id, title, tuple(counts.tolist()), tuple(labels.tolist()), xscale, missing, color
    )  # fmt: skip


PANELS = {"hist": hist}
