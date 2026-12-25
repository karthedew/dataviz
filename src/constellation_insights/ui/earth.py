"""Earth views of a notebook's own layers, on a 3D globe or a 2D map.

They work in any Marimo layout, in the editor and in the application. There is no
store, weekly reader, Overview page, toolbar or Bodies panel. Search, pin and place
labels are the Overview's. A view remembers its camera under its ``id``, so two views
in one notebook need different ids.
"""

import json
import math
import numbers
import re
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache

import marimo as mo
import numpy as np
import pandas as pd

from ..geography import imagery, places
from ..geography.outlines import hull
from ..notebook_state.session import context
from .assets import ROOT as ASSETS
from .assets import read as _bytes
from .assets import url as asset_url

VIEWS = ("globe", "tiles")
TRAILS = (1, 3, 6, 12, 24)
SYMBOLS = ("dot", "bolt", "diamond", "ring", "flash")
_SCRIPTS = (
    "vendor/leaflet.css", "vendor/leaflet.js", "borders.js", "tiles.js", "atlas.css",
    "globe.js", "ephemeris.js", "replay.js",
)  # fmt: skip
_GLOBE = (
    "vendor/cesium.js", "vendor/cesium-assets.js", "terrain.js", "cesium-globe.js",
    "vendor/three.js", "space.js",
)  # fmt: skip
_CONTROLS = (
    "sunlight.css", "sunlight.js", "sky.css", "insights.css", "navigation.js",
    "places.js", "geography.js", "geography.css", "host.js", "atlas-view.css",
    "atlas-view.js", "app.js",
)  # fmt: skip


def _ms(values, name):
    """UTC milliseconds. A time without a zone counts as UTC, and text that is not a
    time counts as missing. A number could be seconds, milliseconds or nanoseconds."""
    values = list(values)
    if any(isinstance(v, numbers.Number) and not pd.isna(v) for v in values):
        raise ValueError(f"{name} times must be datetimes or ISO text, not numbers")
    times = pd.to_datetime(
        pd.Series(values, dtype=object), utc=True, format="mixed", errors="coerce"
    )
    if times.isna().any():
        raise ValueError(f"{name} has {int(times.isna().sum())} missing times")
    return ((times - pd.Timestamp(0, tz="UTC")) // pd.Timedelta("1ms")).tolist()


def _column(data, field, name):
    if field not in data:
        raise ValueError(f"{name} has no column {field!r}")
    return list(data[field])


def _numbers(data, field, name):
    values = np.asarray(
        pd.to_numeric(pd.Series(_column(data, field, name)), errors="coerce"), float
    )
    if not np.isfinite(values).all():
        raise ValueError(f"{name} has missing values in {field!r}")
    return values.tolist()


def _coverage(value, name):
    if value is None:
        return None
    spans = [_ms(pair, f"{name} coverage") for pair in value]
    if any(start >= end for start, end in spans):
        raise ValueError(f"{name} coverage must end after it starts")
    return sorted(spans)


@dataclass(frozen=True)
class Layer:
    """Records and how a view draws them. Build one with points() or outlines()."""

    id: str
    title: str
    geometry: str
    columns: dict
    key: str | None
    unit: str = ""
    color: str = "#62dfff"
    symbol: str = "dot"
    visible: bool = True
    coverage: list | None = None
    source: str = ""
    description: str = ""
    time_scale: list | None = None

    def __len__(self):
        return len(self.columns["time"])

    def model(self, start, end):
        covered = self.coverage is None or any(
            a < end and b > start for a, b in self.coverage
        )
        return {
            "key": self.id,
            "title": self.title,
            "geometry": self.geometry,
            "mode": "events",
            "icon": "map" if self.geometry == "outlines" else "map-pin",
            "color": self.color,
            "symbol": self.symbol,
            "visible": self.visible,
            "available": covered,
            "coverage": self.coverage,
            "valued": "value" in self.columns,
            "labelled": "label" in self.columns,
            "columns": self.columns,
            "source": {
                "unit": self.unit,
                "variable": self.title,
                "agency": self.source,
                "description": self.description,
            },
            **({"timeScale": self.time_scale} if self.time_scale is not None else {}),
        }


def _layer(geometry, data, columns, *, id, title, key, color, symbol, **style):
    name = f"Layer {id}"
    # A saved view names every layer, and it must stay small.
    if not isinstance(id, str) or not re.fullmatch("[A-Za-z][A-Za-z0-9_.-]{0,63}", id):
        raise ValueError(
            f"Invalid layer id {id!r}. Start with a letter and use at most 64 characters."
        )
    if not re.fullmatch("#[0-9a-fA-F]{6}", str(color)):
        raise ValueError(f"{name}: use a six-digit hex color such as #62dfff")
    if symbol not in SYMBOLS:
        raise ValueError(f"{name}: symbol must be one of {', '.join(SYMBOLS)}")
    n = len(columns["time"])
    keys = _column(data, key, name) if key else range(n)
    keys = [str(v.item() if hasattr(v, "item") else v) for v in keys]
    if len(set(keys)) != n:
        raise ValueError(f"{name}: record keys must be unique")
    order = sorted(range(n), key=columns["time"].__getitem__)
    columns = {k: [v[i] for i in order] for k, v in {"key": keys, **columns}.items()}
    return Layer(
        id, title, geometry, columns, key, color=color, symbol=symbol,
        coverage=_coverage(style.pop("coverage"), name), **style,
    )  # fmt: skip


def _frame(data, name):
    if hasattr(data, "columns"):
        return data
    try:
        columns = {k: list(v) for k, v in data.items()}
    except AttributeError, TypeError:
        raise TypeError(f"{name} needs a data frame or a mapping of columns") from None
    # Columns of different lengths would silently pair the wrong values.
    if len({len(v) for v in columns.values()}) > 1:
        raise ValueError(f"{name}: every column needs the same number of rows")
    return columns


def points(
    data, *, id, title, lat="lat", lon="lon", time="time", value=None, unit="",
    label=None, key=None, color="#62dfff", symbol="dot", visible=True,
    coverage=None, source="", description="", time_scale=None,
):  # fmt: skip
    """Observations at one place and time each, from a data frame or columns.

    ``key`` names the column whose values identify a record to a selection.
    ``coverage`` lists the (start, end) spans that were observed, so a view can tell
    a time without data from a time without events.
    ``symbol="flash"`` pulses on arrival and colors each record by occurrence time.
    ``time_scale=(first, last)`` fixes its elapsed-time color legend across filters;
    without it the first and last records in this layer define that scale.
    """
    name = f"Layer {id}"
    if time_scale is not None:
        if symbol != "flash":
            raise ValueError(f'{name}: time_scale needs symbol="flash"')
        if not isinstance(time_scale, (tuple, list)) or len(time_scale) != 2:
            raise ValueError(f"{name}: time_scale needs (first, last) UTC times")
        time_scale = _ms(time_scale, f"{name} time_scale")
        if time_scale[1] < time_scale[0]:
            raise ValueError(f"{name}: time_scale must end at or after it starts")
    rows = _frame(data, name)
    ys, xs = (
        np.asarray(pd.to_numeric(pd.Series(_column(rows, c, name)), errors="coerce"))
        for c in (lat, lon)
    )
    with np.errstate(invalid="ignore"):
        bad = ~((np.abs(ys) <= 90) & (np.abs(xs) <= 180))
    if bad.any():
        raise ValueError(f"{name} has {int(bad.sum())} rows without a valid location")
    columns = {
        "time": _ms(_column(rows, time, name), name),
        "lat": np.round(ys, 5).tolist(),
        "lon": np.round(xs, 5).tolist(),
    }
    if value is not None:
        columns["value"] = _numbers(rows, value, name)
    if label is not None:
        columns["label"] = [str(v) for v in _column(rows, label, name)]
    return _layer(
        "points", rows, columns, id=id, title=title, key=key, color=color,
        symbol=symbol, unit=unit, visible=visible, coverage=coverage, source=source,
        description=description,
        time_scale=time_scale,
    )  # fmt: skip


def outlines(
    data, *, id, title, outline="outline", start="start", end="end", value=None,
    unit="", label=None, key=None, color="#ffd27a", visible=True, coverage=None,
    source="", description="",
):  # fmt: skip
    """Areas that last from ``start`` to ``end``. Each row has its own (lat, lon) ring.

    ``ci.ui.hull(lat, lon)`` gives the ring around a group of observations.
    """
    name = f"Layer {id}"
    rows = _frame(data, name)
    rings = []
    for i, ring in enumerate(_column(rows, outline, name)):
        try:
            ring = [(round(float(a), 5), round(float(b), 5)) for a, b in ring]
        except TypeError, ValueError:
            ring = []
        valid = [p for p in ring if abs(p[0]) <= 90 and abs(p[1]) <= 540]
        if len(set(ring)) < 3 or len(valid) < len(ring):
            raise ValueError(
                f"{name} row {i} needs at least three valid (lat, lon) vertices"
            )
        rings.append(ring)
    columns = {
        "time": _ms(_column(rows, start, name), name),
        "end": _ms(_column(rows, end, name), name),
        "outline": rings,
    }
    if any(a > b for a, b in zip(columns["time"], columns["end"], strict=True)):
        raise ValueError(f"{name} has an outline that ends before it starts")
    if value is not None:
        columns["value"] = _numbers(rows, value, name)
    if label is not None:
        columns["label"] = [str(v) for v in _column(rows, label, name)]
    return _layer(
        "outlines", rows, columns, id=id, title=title, key=key, color=color,
        symbol="dot", unit=unit, visible=visible, coverage=coverage, source=source,
        description=description,
    )  # fmt: skip


# --- The document -------------------------------------------------------------


@cache
def _notices():
    return "\n".join(
        p.read_text() for p in sorted((ASSETS / "vendor").glob("*.LICENSE"))
    )


def _asset(path, served):
    """The Earth document is a virtual file, so editor assets are its siblings."""
    return asset_url(path, served, relative=True)


def _json(value):
    return json.dumps(value, separators=(",", ":"), allow_nan=False).replace(
        "<", r"\u003c"
    )


def document(model, *, served=None, imagery_served=False):
    """The view's own page. ``served`` is the application's asset address, if any."""
    globe = model["view"] == "globe"
    files = [*_SCRIPTS, *(_GLOBE if globe else ()), *_CONTROLS]
    textures = ["day", "stars", *(("night", "clouds", "specular") if globe else ())]
    settings = {
        "textures": {k: _asset(f"textures/{k}.webp", served) for k in textures},
        "regionalImagery": imagery.configuration(served=imagery_served),
        "blueMarble": imagery.blue_marble(served=imagery_served),
        "placeCatalog": _asset("places.json", served),
    }
    tags = "".join(
        f'<link rel="stylesheet" href="{_asset(p, served)}">'
        if p.endswith(".css")
        else f'<script src="{_asset(p, served)}"></script>'
        for p in files
    )
    constants = ",".join(f"{k}={_json(v)}" for k, v in settings.items())
    font = _asset("vendor/inter.woff2", served)
    icons = _bytes("vendor/icons.json").decode()
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Earth view</title>
<style>@font-face{{font-family:Inter;src:url('{font}');font-weight:100 900}}
body{{margin:0;background:#06070a;color:#fff}}</style>
</head><body><main id="atlas"></main>
<script>const pages=null,initial={_json(model)},{constants},icons={icons};
for (const k in textures) textures[k] = new URL(textures[k], document.baseURI).href;</script>
{tags}
<!-- Third-party notices
{_notices()}
-->
</body></html>"""


class EarthView(mo.Html):
    """A displayed Earth view. ``ci_layers`` maps each layer id to its key column."""

    ci_layers: dict


def _session():
    """What the application says about this session, and the token of its frame.

    Both are empty in the editor. The application accepts a message from the view
    only with the token that it put in the notebook's address.
    """
    if not mo.running_in_notebook():
        return {}, None
    token = mo.query_params().get("_ci_host")
    return context() or {}, token if isinstance(token, str) else None


def _place(center):
    """Centre coordinates, and the pin of a named place."""
    if isinstance(center, str):
        found = places.search(center)
        if found is None:
            raise ValueError(f"No matching city or coordinates for {center!r}")
        center = found
    if isinstance(center, places.Place):
        pin = {
            "name": center.name, "lat": center.lat, "lon": center.lon, "id": center.id,
            "country": center.country, "region": center.region,
            "population": center.population, "capital": center.capital,
            "label": center.label,
        }  # fmt: skip
        return [center.lat, center.lon], pin
    try:
        lat, lon = (float(v) for v in center)
    except TypeError, ValueError:
        lat = lon = math.nan
    if not (abs(lat) <= 90 and abs(lon) <= 180):
        raise ValueError("center needs a latitude and longitude in degrees")
    return [lat, lon], None


def _extent(layers):
    """A centre and Web Mercator zoom that show every record, or None without any."""
    ys, xs = [], []
    for layer in layers:
        if layer.geometry == "points":
            ys += layer.columns["lat"]
            xs += layer.columns["lon"]
        else:
            for ring in layer.columns["outline"]:
                ys += [a for a, _ in ring]
                xs += [b for _, b in ring]
    if not ys:
        return None
    # Measure longitudes from the first record, so a group across 180° stays whole.
    origin = xs[0]
    xs = [origin + (x - origin + 180) % 360 - 180 for x in xs]
    span = max(max(ys) - min(ys), max(xs) - min(xs), 0.5)
    lon = (max(xs) + min(xs)) / 2
    lon -= 360 * round(lon / 360)
    zoom = max(1, min(8, math.floor(math.log2(360 / span))))
    return [(max(ys) + min(ys)) / 2, lon], zoom


def atlas(
    view="globe", layers=(), *, id="atlas", center=None, zoom=None, window=None,
    time=None, trail_hours=6, height=520, focus=None, speed=None,
):  # fmt: skip
    """Show layers on a 3D globe (``view="globe"``) or a 2D map (``"tiles"``).

    ``center`` is a city name, ``(lat, lon)`` or a ``ci.places.Place``. Without one,
    the view shows every record. ``window`` is the (start, end) of the replay and
    ``time`` its first cursor. A reader's camera, time and layers stay through
    reruns, and replay never starts by itself. A changed ``focus`` key fits the new
    content once, then remembers subsequent camera moves. ``speed`` is simulated
    seconds per real second; omitted, the application uses its usual replay speed.
    """
    if view not in VIEWS:
        raise ValueError("view must be globe or tiles")
    if isinstance(trail_hours, bool) or trail_hours not in TRAILS:
        raise ValueError("trail_hours must be 1, 3, 6, 12 or 24")
    if zoom is not None:
        if isinstance(zoom, bool) or not isinstance(zoom, numbers.Real):
            zoom = math.nan
        if not math.isfinite(zoom):
            raise ValueError("zoom must be a finite number")
        zoom = float(zoom)
    if not isinstance(id, str) or not re.fullmatch("[a-z][a-z0-9_-]{0,63}", id):
        raise ValueError(f"Invalid view id {id!r}. Use lowercase letters and digits.")
    if type(height) is not int or height < 1:
        raise ValueError("height must be a positive whole number of pixels")
    if focus is not None and (not isinstance(focus, str) or not 1 <= len(focus) <= 200):
        raise ValueError("focus must be text with 1 to 200 characters, or None")
    if speed is not None and (
        isinstance(speed, bool)
        or not isinstance(speed, numbers.Real)
        or not math.isfinite(speed)
        or speed <= 0
    ):
        raise ValueError("speed must be a positive finite number of seconds per second")
    if isinstance(layers, Layer) or not isinstance(layers, Iterable):
        raise TypeError("Build each layer with ci.ui.points or ci.ui.outlines")
    layers = list(layers)
    if not all(isinstance(layer, Layer) for layer in layers):
        raise TypeError("Build each layer with ci.ui.points or ci.ui.outlines")
    ids = [layer.id for layer in layers]
    if len(ids) != len(set(ids)):
        raise ValueError("Layer ids must be unique within a view")
    if window is not None:
        try:
            start, end = _ms(window, "window")
        except TypeError, ValueError:
            raise ValueError(
                "window must be (start, end) as datetimes or ISO text"
            ) from None
    else:
        edges = [
            t for x in layers for k in ("time", "end") for t in x.columns.get(k, [])
        ]
        edges += [t for x in layers for pair in x.coverage or [] for t in pair]
        if not edges:
            raise ValueError("Pass window=(start, end) when the layers have no records")
        start, end = min(edges), max(edges)
        # Records at one instant still need a span to replay. The trail on either
        # side shows them arrive and fade.
        if start == end:
            start, end = start - trail_hours * 3600000, end + trail_hours * 3600000
    if start >= end:
        raise ValueError("window must end after it starts")
    pin = None
    if center is not None:
        center, pin = _place(center)
    elif fitted := _extent(layers):
        center, zoom = fitted[0], fitted[1] if zoom is None else zoom
    if time is None:
        times = [t for x in layers for t in x.columns["time"] if start <= t <= end]
        cursor = max(times, default=end)
    else:
        try:
            (cursor,) = _ms([time], "time")
        except ValueError:
            raise ValueError("time must be a datetime or ISO text") from None
    host, token = _session()
    model = {
        "kind": "replay",
        "view": view,
        "embed": {"id": id, "token": token, **({"focus": focus} if focus else {})},
        "center": center or [22, -92],
        "place": pin,
        "zoom": zoom,
        "time": min(max(cursor, start), end),
        "replay": {
            "start": start,
            "end": end,
            "hours": int(trail_hours),
            **({"speed": float(speed)} if speed is not None else {}),
            "layers": [layer.model(start, end) for layer in layers],
        },
    }
    page = document(
        model, served=host.get("assets"), imagery_served=host.get("imagery", False)
    )
    frame = mo.iframe(page, height=f"{height}px").text.replace(
        "onload='__resizeIframe(this)'",
        f"title='Earth view' style='display:block;width:100%;height:{height}px;border:0'",
    )
    shown = EarthView(frame)
    shown.ci_layers = {layer.id: layer.key for layer in layers}
    return shown


def map(center, layers=(), **options):
    """A 2D map at ``center``: a city name, ``(lat, lon)`` or a ``ci.places.Place``."""
    return atlas(view="tiles", layers=layers, center=center, **options)


__all__ = ["atlas", "hull", "map", "outlines", "points"]
