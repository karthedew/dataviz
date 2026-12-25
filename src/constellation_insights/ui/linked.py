"""Components that share selections. The browser script draws and connects them.

Place them inside ``ci.ui.workspace`` or ``ci.ui.grid``. Components in the same
workspace share a time cursor and a brushed range. Marimo removes tags it does not
know from content it cleans, such as ``mo.lazy``, so components cannot go there.
"""

import hashlib
import json
import math
import re
from datetime import datetime, timedelta
from functools import cache
from html import escape, unescape
from pathlib import Path

import marimo as mo
import numpy as np
import pandas as pd
from marimo._plugins.ui._core.ui_element import UIElement

from ..notebook_state.selections import Interval, SelectedID, Selection, table_rows
from ..notebook_state.session import context
from .assets import content_url
from .components import series_colors

# The browser hides this once it draws a component. It remains where the script is
# missing, as in a bare mo.vstack, and where Marimo removed the component's tag.
_FALLBACK = (
    '<span slot="fallback">Put this output directly in ci.ui.grid() or '
    "ci.ui.workspace(). It cannot be drawn inside mo.lazy().</span>"
)
# Browsers read larger whole numbers as a neighboring one.
_EXACT = 2**53 - 1


@cache
def runtime_bundle():
    """The shared browser script and the revision of its complete content."""
    folder = Path(__file__).parent
    browser = folder / "browser"
    bundle = json.loads((browser / "bundle.json").read_text())
    # The solar view reuses the atlas's tested clock, rotation and photosphere.
    # One closure keeps their helper names private when several outputs mount.
    solar = b"\n".join(
        (folder.parent / "assets" / name).read_bytes() for name in bundle["libraries"]
    )
    # Keep the original forecast and activity charts as reusable renderers. Each
    # component supplies a shadow-root query function instead of a global DOM.
    reports = (
        (browser / "solar-reports.js")
        .read_bytes()
        .replace(
            b"/* solar-renderers */",
            (folder.parent / "assets/solar-plots.js").read_bytes(),
        )
    )
    report_style = (folder.parent / "assets/solar-plots.css").read_text() + (
        browser / "solar-reports.css"
    ).read_text()
    style = "\n".join((browser / name).read_text() for name in bundle["styles"])
    modules = b"\n".join((browser / name).read_bytes() for name in bundle["modules"])
    script = (
        b"(() => {\nconst clamp = (x, a, b) => Math.min(b, Math.max(a, x));\n"
        + solar
        + b"\n"
        + reports
        + f"\nconst solarReportStyle = {json.dumps(report_style)};\n".encode()
        + f"const workspaceStyle = {json.dumps(style)};\n".encode()
        + modules
        + b"\n})();"
    )
    return script, hashlib.sha256(script).hexdigest()[:12]


def runtime():
    """Reuse a host/session script; keep standalone exports self-contained."""
    served = (context() or {}).get("assets")
    source, revision = runtime_bundle()
    if served:
        url = f"{served.rstrip('/')}/workspace-runtime.js?v={revision}"
    else:
        url = content_url(source, f"workspace-runtime-{revision}.js")
    return f'<script src="{escape(url, quote=True)}"></script>'


class Component(mo.Html):
    """A browser component. A layout adds the script once for everything it holds."""

    def _mime_(self):
        # Displayed on its own, outside any layout.
        return "text/html", self.text + runtime()


def _attribute(value):
    text = json.dumps(value, separators=(",", ":"), allow_nan=False)
    for character, entity in (("&", "&amp;"), ("<", "&lt;"), ("'", "&#39;")):
        text = text.replace(character, entity)
    return f"'{text}'"


def component(tag, view, *, selection=None, binds=(), inner=""):
    """Markup for one browser component with the Marimo controls it can write to."""
    spec = ""
    if selection is not None:
        spec = f" data-selection={_attribute(selection.spec())}"
        binds = (selection, *binds)
    controls = "".join(
        f'<span slot="bind" data-name="{x.name}" hidden>{x.ui.text}</span>'
        for x in binds
    )
    return Component(
        f"<{tag}{spec} data-view={_attribute(view)}>"
        f"{inner}{controls}{_FALLBACK}</{tag}>"
    )


def _check(caller, selection):
    if not isinstance(selection, Selection):
        raise TypeError(
            f"{caller}: pass selection=ci.ui.selection(...), "
            f"not a {type(selection).__name__}."
        )


def _check_interval(caller, argument, value):
    if value is not None and not isinstance(value, Interval):
        raise TypeError(
            f"{caller}: pass {argument}=ci.ui.interval(...), "
            f"not a {type(value).__name__}."
        )


def _plain(value):
    """A JSON value. Missing numbers, times and text all become None."""
    # Most table cells are already Python scalars; pandas' general missing-value
    # machinery is only needed for extension, NumPy and date/time values.
    if value is None or type(value) in (str, int, bool):
        return value
    if type(value) is float:
        return value if math.isfinite(value) else None
    if getattr(value, "ndim", 0):
        return str(value)
    # NumPy turns nanosecond times into bare integers, so convert them first.
    if isinstance(value, (np.datetime64, datetime)):
        value = pd.Timestamp(value)
    elif isinstance(value, (np.timedelta64, timedelta)):
        value = pd.Timedelta(value)
    value = value.item() if hasattr(value, "item") else value
    if pd.api.types.is_scalar(value) and pd.isna(value):
        return None
    if isinstance(value, float) and math.isinf(value):
        return None
    if isinstance(value, pd.Timestamp):
        zoned = value.tz_convert("UTC") if value.tzinfo else value
        return f"{zoned.tz_localize(None)} UTC"
    return value if isinstance(value, (str, int, float)) else str(value)


def _shown(row, columns):
    """The fields of a record for a table or a details list."""
    values = [_plain(row[c]) for c in columns]
    return [str(v) if isinstance(v, int) and abs(v) > _EXACT else v for v in values]


def _records(caller, data, columns=(), *, all_columns=False):
    # A chart often uses two columns of a much wider frame. Keep the complete
    # schema for validation/defaults, but materialize only the fields it reads.
    known = list(data.columns) if isinstance(data, pd.DataFrame) else None
    for name in columns:
        if known is not None and name not in known:
            raise ValueError(f"{caller}: the data has no {name!r} column.")
    if known is not None and not all_columns:
        data = data.loc[:, list(dict.fromkeys(columns))]
    rows, found = table_rows(data)
    if known is None:
        known = found
        for name in columns:
            if known is not None and name not in known:
                raise ValueError(f"{caller}: the data has no {name!r} column.")
    return rows, known or []


def _ids(rows, selection):
    values = (row[selection.key] for row in rows)
    return [str(v.item() if hasattr(v, "item") else v) for v in values]


def _milliseconds(values):
    """UTC milliseconds. A time without a zone counts as UTC, a missing one as None."""
    times = pd.to_datetime(
        pd.Series(list(values), dtype=object), utc=True, format="mixed"
    )
    # Rounding down keeps the browser and Python on the same side of a range's edge.
    times = times.dt.floor("ms")
    return [None if pd.isna(t) else round(t.timestamp() * 1000) for t in times]


def table(data, *, selection, columns=None, filter=None, time=None, page_size=100):
    """Show records as rows. Selecting a row selects its record everywhere.

    ``filter`` is an interval. Once a scientist applies it, only rows whose ``time``
    column falls inside stay visible. The end is exclusive.

    ``page_size`` defaults to 100 rows per page. Pass ``None`` to show all matching
    rows in the table's scrollable area, without Previous and Next controls.
    """
    caller = "ci.ui.table"
    _check(caller, selection)
    _check_interval(caller, "filter", filter)
    if (filter is None) != (time is None):
        raise ValueError(f"{caller}: pass filter= and time= together.")
    if page_size is not None and (type(page_size) is not int or page_size < 1):
        raise ValueError(
            f"{caller}: page_size must be a positive whole number or None."
        )
    needed = [selection.key, *(columns or ()), *([time] if time else ())]
    rows, known = _records(caller, data, needed, all_columns=not columns)
    columns = list(columns or (c for c in known if c != selection.key))
    view = {
        "columns": [str(c) for c in columns],
        "ids": _ids(rows, selection),
        "rows": [_shown(row, columns) for row in rows],
        "page": page_size,
    }
    if filter is not None:
        view |= {
            "filter": filter.spec(),
            "times": _milliseconds(row[time] for row in rows),
        }
    return component("ci-table", view, selection=selection)


def details(
    data,
    *,
    selection,
    columns=None,
    title=None,
    subtitle=None,
    summary=None,
    secondary=(),
    layout="default",
):
    """Show the selected record, optionally as a readable summary card.

    ``title``, ``subtitle`` and ``summary`` name text columns. ``secondary`` names
    fields placed under a disclosure; ``columns`` selects the always-visible facts.
    ``layout="compact"`` uses a small heading and a two-column fact grid.
    Without presentation options, the original definition-list layout is retained.
    All values are text, never HTML.
    """
    caller = "ci.ui.details"
    _check(caller, selection)
    if layout not in ("default", "compact"):
        raise ValueError(f"{caller}: layout must be 'default' or 'compact'.")
    header = {
        k: v
        for k, v in {"title": title, "subtitle": subtitle, "summary": summary}.items()
        if v is not None
    }
    if any(not isinstance(v, str) for v in header.values()):
        raise TypeError(
            f"{caller}: title, subtitle and summary must name text columns."
        )
    if isinstance(secondary, str):
        raise TypeError(f"{caller}: secondary must be a sequence of column names.")
    secondary = list(secondary)
    needed = [selection.key, *(columns or ()), *header.values(), *secondary]
    rows, known = _records(caller, data, needed, all_columns=not columns)
    presentation = bool(header or secondary or layout == "compact")
    primary = (
        list(columns)
        if columns is not None
        else [
            c
            for c in known
            if not presentation
            or c not in {selection.key, *header.values(), *secondary}
        ]
    )
    if not presentation:
        primary = list(columns or known)
    fields = list(dict.fromkeys([*primary, *header.values(), *secondary]))
    values = [_shown(row, fields) for row in rows]
    records = dict(zip(_ids(rows, selection), values, strict=True))
    view = {"fields": [str(c) for c in fields], "rows": records}
    if presentation:
        view["presentation"] = {
            **header,
            "columns": [str(c) for c in primary],
            "secondary": [str(c) for c in secondary],
        }
        if layout == "compact":
            view["presentation"]["layout"] = layout
    return component("ci-details", view, selection=selection)


def solar_disk(data, *, selection, lat="lat", lon="lon", replay=None):
    """Show record positions on the Sun as seen from Earth, with west to the right.

    Coordinates are degrees north and west of disk center. Records without a visible
    position stay selectable elsewhere, and the disk counts them. Optional ``replay``
    supplies ISO start/end, dated flare events and daily region reports.
    """
    caller = "ci.ui.solar_disk"
    _check(caller, selection)
    rows, _ = _records(caller, data, [selection.key, lat, lon])
    pins, hidden = [], 0
    for key, row in zip(_ids(rows, selection), rows, strict=True):
        place = [_plain(row[lat]), _plain(row[lon])]
        if None in place or max(map(abs, place)) > 90:
            hidden += 1
        else:
            pins.append([key, *place])
    view = {"pins": pins, "hidden": hidden}
    if replay is not None:
        if (
            not isinstance(replay, dict)
            or not {"start", "end", "events", "regions"} <= replay.keys()
        ):
            raise ValueError(
                "ci.ui.solar_disk: replay needs start, end, events and regions."
            )
        start, end = pd.Timestamp(replay["start"]), pd.Timestamp(replay["end"])
        if pd.isna(start) or pd.isna(end) or start >= end:
            raise ValueError("ci.ui.solar_disk: replay end must follow its start.")
        view["replay"] = replay
    return component("ci-disk", view, selection=selection)


def _duration(delta):
    """Words for a tolerance, such as ``5 min`` or ``1 h 30 min``."""
    seconds = delta.total_seconds()
    parts = []
    for size, unit in ((86400, "d"), (3600, "h"), (60, "min")):
        count, seconds = divmod(seconds, size)
        if count:
            parts.append(f"{count:.0f} {unit}")
    if seconds or not parts:
        parts.append(f"{seconds:g} s")
    return " ".join(parts)


def time_series(
    data,
    *,
    time="time",
    value="value",
    label="",
    unit="",
    marker=None,
    brush=None,
    tolerance=None,
    colors=None,
):
    """Draw measurements over UTC time.

    ``value`` is a column, a list of columns, or a mapping of columns to the names in
    the legend. Several columns share the unit and scale. A missing value breaks its
    own line. ``colors`` is a hex color, or one for each column.

    ``marker`` is a time field of a selection. Each record gets its own marker, also
    when two share a time. ``brush`` is the interval that **Filter** applies. With
    ``tolerance``, such as ``"5min"``, the chart reports the nearest sample no further
    away than that, and breaks the line across longer gaps.
    """
    caller = "ci.ui.time_series"
    _check_interval(caller, "brush", brush)
    if marker is not None and not hasattr(marker, "selection"):
        raise TypeError(f'{caller}: pass marker=<selection>.field("<time column>").')
    if isinstance(value, dict):
        names = {column: str(name) for column, name in value.items()}
    elif isinstance(value, (list, tuple)):
        names = {column: str(column) for column in value}
    else:
        names = {value: str(value)}
    if not names:
        raise ValueError(f"{caller}: value needs at least one column.")
    shades = series_colors(caller, colors, len(names))
    rows, _ = _records(caller, data, [time, *names])
    times = _milliseconds(row[time] for row in rows)
    if None in times:
        raise ValueError(f"{caller}: row {times.index(None)} has no time.")
    lines = []
    for (column, name), color in zip(names.items(), shades, strict=True):
        points = sorted(
            ([t, _plain(row[column])] for t, row in zip(times, rows, strict=True)),
            key=lambda point: point[0],
        )
        bad = next((v for _, v in points if isinstance(v, str)), None)
        if bad is not None:
            raise ValueError(f"{caller}: {column}={bad!r} is not a number.")
        lines.append({"label": name, "color": color, "points": points})
    view = {"label": label or ", ".join(names.values()), "unit": unit, "marks": []}
    if len(lines) > 1:
        view["series"] = lines
    else:
        view["points"] = lines[0]["points"]
        if colors is not None:
            view["color"] = shades[0]
    selection = None
    if marker is not None:
        selection = marker.selection
        stamps = _milliseconds(row[marker.name] for row in selection.rows)
        marks = zip(selection.ids, stamps, strict=True)
        view["marks"] = [[key, t] for key, t in marks if t is not None]
    if brush is not None:
        view["brush"] = brush.spec()
    if tolerance is not None:
        limit = pd.Timedelta(tolerance)
        if not limit > pd.Timedelta(0):
            raise ValueError(f"{caller}: tolerance must be a positive duration.")
        view["tolerance"] = [limit.total_seconds() * 1000, _duration(limit)]
    return component(
        "ci-series", view, selection=selection, binds=(brush,) if brush else ()
    )


def _chosen_key(output, selection):
    """The key that a Marimo control's value names, or None for no record.

    The value is one key, or the selected rows of a table or an interactive chart.
    """
    kind = type(output).__name__
    value = output.value
    if isinstance(output, mo.ui.table) and value is None:
        return None
    records = isinstance(value, list) and all(isinstance(row, dict) for row in value)
    if hasattr(value, "columns") or records:
        rows, known = table_rows(value)
        if known is not None and selection.key not in known:
            raise ValueError(
                f"ci.ui.link: the {kind} has no {selection.key!r} column "
                f"for selection {selection.name!r}."
            )
        chosen = _ids(rows[:1], selection)
        return chosen[0] if chosen else None
    value = value.item() if hasattr(value, "item") else value
    if value is None:
        return None
    if type(value) not in (str, int):
        raise TypeError(
            f"ci.ui.link: this {kind} has a {type(value).__name__} value. "
            "Link a control whose value is one record's key, or selected rows."
        )
    if str(value) not in selection.ids:
        raise ValueError(
            f"ci.ui.link: {value!r} is not a key of selection {selection.name!r}. "
            "Use None for no record."
        )
    return str(value)


def _link_marks(output, selection):
    """HTML or SVG whose elements carry ``selection.mark(key)``."""
    html = mo.as_html(output).text
    keys = {unescape(key) for key in re.findall('data-ci-id="([^"]*)"', html)}
    if not keys:
        raise TypeError(
            f"ci.ui.link: a {type(output).__name__} cannot publish or receive a "
            "selection. Put selection.mark(key) on the elements of your own HTML or "
            "SVG, show it directly, or use ci.ui.table."
        )
    if unknown := sorted(keys - selection.ids.keys()):
        raise ValueError(
            f"ci.ui.link: mark {unknown[0]!r} is not a key of selection "
            f"{selection.name!r}."
        )
    return component("ci-marks", {}, selection=selection, inner=html)


def link(output, *, selection, layer=None, focus=False):
    """Connect an output that CI did not build.

    A native ``mo.ui.table`` publishes its selected row but cannot show a selection
    made elsewhere. Any other Marimo control whose value is one record's key, such as
    a dropdown, publishes it in the same way, and so does an interactive chart whose
    value is the selected rows. None or no rows clears the selection. Call this
    outside the cell that builds the table or control.

    Your own HTML or SVG publishes and highlights records when its elements carry
    ``selection.mark(key)``. An Earth view
    publishes and receives. Link it again to connect a second selection. Set
    ``focus=True`` to move an Earth view's camera to a newly selected record.
    """
    _check("ci.ui.link", selection)
    if type(focus) is not bool:
        raise TypeError("ci.ui.link: focus must be True or False.")
    if isinstance(output, UIElement):
        if focus:
            raise ValueError(
                "ci.ui.link: focus=True is only supported for an Earth view."
            )
        return component(
            "ci-link",
            {"id": _chosen_key(output, selection)},
            selection=selection,
            inner=output.text,
        )
    layers = getattr(output, "ci_layers", None)
    if layers is None:
        if focus:
            raise ValueError(
                "ci.ui.link: focus=True is only supported for an Earth view."
            )
        return _link_marks(output, selection)
    # A record is named by its key, so another key would select the wrong record.
    matching = [name for name, key in layers.items() if key == selection.key]
    if layer in layers and layer not in matching:
        raise ValueError(
            f"ci.ui.link: layer {layer!r} has the key {layers[layer]!r}, not "
            f"{selection.key!r} of selection {selection.name!r}."
        )
    if not matching:
        raise ValueError(
            f"ci.ui.link: no layer of this view has the key {selection.key!r} of "
            f"selection {selection.name!r}. Pass key= to its layer."
        )
    if layer is None and len(matching) == 1:
        layer = matching[0]
    if layer not in matching:
        raise ValueError(
            f"ci.ui.link: choose layer= from {', '.join(map(repr, matching))} "
            f"for selection {selection.name!r}."
        )
    view = {"layer": layer}
    if focus:
        view["focus"] = True
    linked = component("ci-frame", view, selection=selection, inner=output.text)
    linked.ci_layers = layers
    return linked


def result(output, *, selection):
    """Mark an output that Python computed for a selection.

    Pass the bound control, for example ``selection=chosen``. The browser shows
    ``Updating`` while the output still answers an earlier choice.
    """
    if not isinstance(selection, SelectedID):
        raise TypeError(
            "ci.ui.result: pass the control that this cell reads: "
            "chosen = flare.ui, then selection=chosen."
        )
    declared, chosen = selection._declaration, selection.value
    view = {
        "name": declared.name,
        "seq": declared.seq,
        "id": None if chosen is None else str(chosen),
    }
    return component("ci-result", view, inner=mo.as_html(output).text)
