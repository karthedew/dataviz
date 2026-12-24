"""Queries over everything the pipeline has collected, at full resolution.

The pages show one weekly snapshot, which is a sample. These helpers find, count
and load the rows behind it. They only read the lake.
"""

import json
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from math import cos, radians

import numpy as np
import pandas as pd
import xarray as xr

from constellation_insights.config.declare import load as declarations
from constellation_insights.science import analysis

from . import reads
from .lake import ROOT, DatasetInfo, Lake

# What the notebook loads at most in one query, in memory.
LIMIT_MB = 200
KM_PER_DEGREE = 111.195
# Bytes of one value in memory. Text over 15 letters takes more.
WIDTHS = {"string": 16, "bool": 1}
INTERVALS = {
    "1 minute": "1min",
    "5 minutes": "5min",
    "15 minutes": "15min",
    "1 hour": "1h",
    "3 hours": "3h",
    "6 hours": "6h",
    "1 day": "1D",
    "7 days": "7D",
    "30 days": "30D",
}
# The datasets behind each view. Where several hold the same measurement, the first
# that covers the window is used. The later ones are samples from before collection.
BEHIND = {
    "storms": [("noaa_glm/flashes", "noaa_glm/storm_cases", "noaa_glm/weekly_sample")],
    "lightning": [("noaa_glm/flashes", "noaa_glm/weekly_sample")],
    "fire": [("nasa_firms/detections", "nasa_firms/detections_thinned")],
    "earthquake": [("usgs_quakes/events",)],
    "weather": [("iem_metar/reports", "iem_metar/reports_3h")],
    "space_weather": [
        ("noaa_swpc/xrs", "noaa_swpc/xrs_15m"),
        ("noaa_swpc/flares",),
        ("noaa_kp/observations",),
    ],
    "volcanology": [
        ("usgs_quakes_all/events", "usgs_quakes/events"),
        ("nasa_firms/detections", "nasa_firms/summit_pixels"),
        ("usgs_hans/notices",),
    ],
}
# How much time before and after an event to open with, and km around one reading.
MARGINS = {
    "storms": ("1h", "1h"),
    "lightning": ("1h", "1h"),
    "space_weather": ("1h", "2h"),
    "earthquake": ("1D", "3D"),
    "fire": ("1D", "1D"),
    "weather": ("1D", "1D"),
    "volcanology": ("0h", "0h"),
}
NEARBY_KM = {"lightning": 100, "earthquake": 100, "fire": 50, "weather": 50}


# What there is


def catalog(lake: Lake) -> dict[str, DatasetInfo]:
    """Every declared dataset that holds rows. Reads no rows."""
    decls, _ = declarations(ROOT)
    ids = list(decls.datasets)
    found = zip(ids, reads.parallel(lake.info, ids, lake.workers), strict=True)
    return {
        id: info
        for id, info in found
        if info and info.rows and info.attrs["shape"] == "rows"
    }


def constellations() -> dict[str, str]:
    """The constellation or network of each platform name."""
    decls, _ = declarations(ROOT)
    return {p.name: p.group_name for p in decls.platforms.values()}


def columns(info: DatasetInfo) -> dict[str, str]:
    """What each stored column holds, with its unit."""
    schema = json.loads(info.attrs["variables"])
    return {c: _measure(c, v["attrs"]) for c, v in schema.items() if c != "_key"}


def identity(info: DatasetInfo) -> list[str]:
    """Columns that tell rows apart, such as the X-ray band. `load` always adds them."""
    return list(dict.fromkeys(["time", *info.attrs["key"]]))


def describe(catalog: dict[str, DatasetInfo]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "Dataset": info.attrs["title"],
            "Agency": info.attrs["attribution"],
            "From UTC": _minute(info.first),
            "To UTC": _minute(info.last),
            "Rows": info.rows,
            "Satellites and networks": ", ".join(info.platforms),
            "Main measurement": columns(info)[info.attrs["primary"]],
            "Sampling": info.sampling.get("note") or _design(info),
        }
        for info in catalog.values()
    )


def names(ids: list[str]) -> dict[str, str]:
    """A plain variable name for each dataset. The source is added where two clash."""
    shared = Counter(id.split("/")[1] for id in ids)
    return {
        id: id.replace("/", "_") if shared[id.split("/")[1]] > 1 else id.split("/")[1]
        for id in ids
    }


# Where to start


def behind(catalog: dict[str, DatasetInfo], study: str, start, end) -> list[str]:
    """The datasets that hold the full-resolution rows of a view in this window."""
    chosen = []
    for choices in BEHIND.get(study, ()):
        stored = [id for id in choices if id in catalog]
        covering = [id for id in stored if _overlaps(catalog[id], start, end)]
        chosen += (covering or stored)[:1]
    return chosen


def opening(
    catalog: dict[str, DatasetInfo], study: str, event: Sequence | None = None
) -> tuple[list[str], pd.Timestamp, pd.Timestamp]:
    """Datasets and window to begin with: around an event, or the newest day."""
    first, last = span(catalog)
    if event is not None:
        before, after = map(pd.Timedelta, MARGINS[study])
        start = max(first, (_utc(event[0]) - before).floor("min"))
        end = min(last, (_utc(event[1]) + after).ceil("min"))
        if start < end:
            return behind(catalog, study, start, end), start, end
    # Satellite positions run a day ahead of the clock.
    now = _utc(datetime.now(UTC)).ceil("min")
    chosen = behind(catalog, study, now - timedelta(days=1), now)
    newest = span({id: catalog[id] for id in chosen} or catalog)[1]
    end = max(min(newest, now), first + timedelta(minutes=1))
    return chosen, max(first, end - timedelta(days=1)), end


def span(catalog: dict[str, DatasetInfo]) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Whole minutes that hold every stored row."""
    first = min(_utc(info.first) for info in catalog.values())
    last = max(_utc(info.last) for info in catalog.values())
    return first.floor("min"), last.floor("min") + timedelta(minutes=1)


def gap(info: DatasetInfo, start, end) -> str:
    """Say which part of a window lies outside the stored rows."""
    if not _overlaps(info, start, end):
        ran = f"{_minute(info.first)} to {_minute(info.last)}"
        return f"No rows in this window. They run from {ran}."
    # An hour is the pace of most feeds, so a shorter gap means nothing.
    hour, ends = timedelta(hours=1), []
    if _utc(info.first) - _utc(start) > hour:
        ends.append(f"The first row is from {_minute(info.first)}.")
    if _utc(end) - _utc(info.last) > hour:
        ends.append(f"The last row is from {_minute(info.last)}.")
    return " ".join(ends)


def reach(lat: float, lon: float, lats, lons) -> int:
    """Half the side in km of a box around a point that holds all these places."""
    away = np.abs((np.asarray(lons) - lon + 180) % 360 - 180) * cos(radians(lat))
    far = max(np.abs(np.asarray(lats) - lat).max(), away.max()) * KM_PER_DEGREE
    return max(50, int(np.ceil(far * 1.05 / 10)) * 10)


def box(lat: float, lon: float, km: float) -> tuple[float, float, float, float]:
    """West, south, east and north of a box. West is above east across 180°."""
    if not (-90 <= lat <= 90 and -180 <= lon <= 180 and km > 0):
        raise ValueError("Choose a latitude, a longitude and a distance above 0 km")
    tall = km / KM_PER_DEGREE
    south, north = max(-90.0, lat - tall), min(90.0, lat + tall)
    # Degrees of longitude are shortest at the side nearest a pole.
    narrow = cos(radians(max(abs(south), abs(north))))
    wide = tall / narrow if narrow > 1e-6 else 180.0
    if wide >= 180:
        return -180.0, south, 180.0, north
    west, east = ((x + 180) % 360 - 180 for x in (lon - wide, lon + wide))
    return west, south, east, north


# Counting and loading


def load(
    lake: Lake,
    id: str,
    start,
    end,
    *,
    platforms: list[str] | None = None,
    around: tuple[float, float, float] | None = None,
    columns: list[str] | None = None,
) -> xr.Dataset:
    """Rows with start <= time < end in UTC, by time, with their units.

    `around` is a latitude, a longitude and half the side of a box in km. Only the
    stored days or months that the window touches are opened.
    """
    info = lake.info(id)
    if info is None:
        raise LookupError(f"{id} has not been collected")
    return _read(lake, id, start, end, platforms, around, _wanted(info, columns))


def load_many(lake: Lake, queries: dict[str, dict]) -> dict[str, xr.Dataset]:
    """Run a notebook selection on the pins used to estimate its size."""

    def query(name):
        return load(lake, **queries[name])

    if len(queries) == 1:
        return {name: query(name) for name in queries}
    return dict(zip(queries, reads.parallel(query, queries, lake.workers), strict=True))


def estimate(
    lake: Lake,
    id: str,
    start,
    end,
    *,
    platforms: list[str] | None = None,
    around: tuple[float, float, float] | None = None,
    columns: list[str] | None = None,
) -> tuple[int, float]:
    """Exact rows and approximate MB of `load`, from the filtered columns alone."""
    info = lake.info(id)
    if info is None:
        return 0, 0.0
    rows = _read(lake, id, start, end, platforms, around, ["time"]).sizes["obs"]
    schema = json.loads(info.attrs["variables"])
    width = sum(
        WIDTHS.get(schema[c]["dtype"], 8)
        for c in {"time", "platform", *_wanted(info, columns)}
    )
    return rows, rows * width / 1e6


def code(queries: dict[str, dict], pins: dict[str, str] | None = None) -> str:
    """Python that repeats the queries, one variable for each dataset.

    Names that start with "_" stay inside a marimo cell, so it can be pasted into
    any notebook.
    """
    lines = [
        "from constellation_data.storage import archive as _archive",
        "from constellation_data.storage.lake import Lake as _Lake",
        "",
    ]
    used = {query["id"].split("/")[0] for query in queries.values()}
    if pins := {k: v for k, v in (pins or {}).items() if k in used}:
        lines.append("# Rows may have been added since. For two days, this repeats the")
        lines.append(f"# exact version: _Lake(pins={json.dumps(pins)})")
    lines.append("_lake = _Lake()")
    for name, query in queries.items():
        arguments = [f"    {k}={v!r}," for k, v in query.items() if v is not None]
        lines += [f"{name} = _archive.load(", "    _lake,", *arguments, ")"]
    return "\n".join(lines)


# Showing


def intervals(start, end, most=1500) -> tuple[dict[str, str], str]:
    """Intervals that suit a window, and the finest that still reads well."""
    length = _utc(end) - _utc(start)
    bins = {label: length / pd.Timedelta(v) for label, v in INTERVALS.items()}
    coarsest = list(INTERVALS)[-1]
    fit = [label for label, n in bins.items() if n <= most and n >= 1]
    fit = fit or [coarsest if length > timedelta(days=1) else "1 minute"]
    best = next((label for label in fit if bins[label] <= 200), fit[-1])
    return {label: INTERVALS[label] for label in fit}, best


def series(data: xr.Dataset) -> dict[str, dict[str, str]]:
    """The separate series in a dataset, such as one satellite and X-ray band.

    Columns that are different on every row name single events, not series.
    """
    fields = {}
    for name in dict.fromkeys(["platform", *data.attrs["key"]]):
        if name in data and data[name].dtype.kind == "T":
            found = len(np.unique(data[name].values))
            if 1 < found <= 300 and found < data.sizes["obs"]:
                fields[name] = data[name].values
    if not fields:
        return {}
    found = pd.DataFrame(fields).drop_duplicates().sort_values(list(fields))
    return {" · ".join(row.values()): row for row in found.to_dict("records")}


def mixes(data: xr.Dataset) -> bool:
    """Whether all rows together would mix different quantities.

    Away from Earth a series is a band, an energy or a file type. On Earth it is a
    place or a satellite that measures the same thing.
    """
    return data.attrs["frame"] != "earth" and bool(series(data))


def measurements(data: xr.Dataset) -> dict[str, str | None]:
    """What can be drawn over time, the main measurement first, by its label.

    A main measurement in words, such as an alert level, can only be counted.
    """
    main = data.attrs["primary"]
    numbers = [
        c for c in data.variables if data[c].dtype.kind in "fi" and c not in _UNDRAWN
    ]
    found = {
        f"{_measure(c, data[c].attrs)} · {c}": c
        for c in sorted(numbers, key=lambda c: c != main)
    }
    count = {"Number of rows": None}
    return found | count if main in numbers else count | found


def timeline(
    data: xr.Dataset,
    start,
    end,
    interval: str,
    statistic: str,
    column: str | None = None,
    only: dict[str, str] | None = None,
) -> tuple[pd.DataFrame, str]:
    """One statistic per UTC interval and its label, or the rows when no column."""
    keep = np.ones(data.sizes["obs"], dtype=bool)
    for name, value in (only or {}).items():
        keep &= data[name].values == value
    values = data[column].values[keep].astype(float) if column else np.ones(keep.sum())
    rows = xr.Dataset(
        {"value": ("obs", values)}, coords={"time": ("obs", data.time.values[keep])}
    )
    frame = analysis.aggregate(
        analysis.select(rows, start, end), start, end, interval, statistic
    )
    if not column:
        frame["value"] = frame["count"].astype(float)
        return frame.assign(trend=np.nan), "Rows per interval"
    return frame.assign(trend=np.nan), _measure(column, data[column].attrs)


_UNDRAWN = {"time", "lat", "lon", "hg_lat", "hg_lon", "flash"}


def _read(lake, id, start, end, platforms, around, wanted) -> xr.Dataset:
    where = []
    if platforms is not None:
        where.append(("platform", "in", np.array(platforms, dtype="T")))
    west = east = 0.0
    if around:
        west, south, east, north = box(*around)
        where += [("lat", ">=", south), ("lat", "<=", north)]
    if west > east:
        wanted = [*wanted, "lon"]
    elif around:
        where += [("lon", ">=", west), ("lon", "<=", east)]
    # The lake includes both ends of a window. Here windows can follow each other.
    last = _utc(end) - pd.Timedelta("1us")
    data = lake.read(id, start=_utc(start), end=last, where=where, columns=wanted)
    if west > east:
        data = data.isel(obs=(data.lon >= west) | (data.lon <= east))
    return data


def _wanted(info, chosen) -> list[str]:
    stored = list(columns(info))
    if chosen is None:
        return stored
    needed = {"platform", *identity(info), *chosen}
    unknown = [c for c in chosen if c not in stored]
    return [*(c for c in stored if c in needed), *unknown]


def _measure(name: str, attrs: dict) -> str:
    title = attrs.get("long_name") or attrs.get("standard_name", name)
    title = title[:1].upper() + title[1:].replace("_", " ")
    units = attrs.get("units", "1")
    return title if units == "1" or " since " in units else f"{title} ({units})"


def _design(info) -> str:
    design = info.sampling.get("design", "not stated")
    if design == "complete":
        return "Every row the source publishes."
    return f"Sampling: {design.replace('_', ' ')}."


def _overlaps(info, start, end) -> bool:
    return _utc(info.first) < _utc(end) and _utc(info.last) >= _utc(start)


def _utc(time) -> pd.Timestamp:
    stamp = pd.Timestamp(time)
    return stamp.tz_convert(None) if stamp.tzinfo else stamp


def _minute(time: datetime) -> str:
    return f"{time:%Y-%m-%d %H:%M}"
