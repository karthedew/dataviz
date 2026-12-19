"""The shape every stored dataset shares, checked before each commit.

A dataset that passes `check` can be drawn on the globe, the flat map or a time
axis without code written for it. Feeds differ in their variables, never in the
names, units or encoding of time and position.
"""

import json
from collections.abc import Iterator
from dataclasses import dataclass
from hashlib import blake2b
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd
import xarray as xr

if TYPE_CHECKING:
    from .declare import Column, Dataset

CONVENTIONS = "CF-1.11"
# Appending to a group stored in minutes silently rounds finer timestamps, so
# every time is an integer count of microseconds from one fixed epoch.
EPOCH_UNITS = "microseconds since 1970-01-01"
CALENDAR = "proleptic_gregorian"
# A missing time. In `end` it means the event is still open. Reads back as NaT.
OPEN = np.iinfo("int64").min
EPOCH_FORMATS = {"s": 1e6, "ms": 1e3, "us": 1.0}

FRAMES = {
    # Positions on or above Earth. Elevation is NaN when the source has none.
    "earth": ("lat", "lon", "elevation"),
    # Heliographic positions can never reach an Earth map by accident.
    "sun": ("hg_lat", "hg_lon"),
    # In-situ measurements without a map position, such as the L1 solar wind.
    "space": (),
}
GRID_AXES = {"earth": ("lat", "lon"), "sun": ("hpy", "hpx")}
DATUMS = ("WGS84", "mean_sea_level", "unspecified")

_TIME = {"units": EPOCH_UNITS, "calendar": CALENDAR}
FIXED = {
    "time": {**_TIME, "standard_name": "time", "axis": "T"},
    "end": {**_TIME, "long_name": "End"},
    "lat": {"standard_name": "latitude", "units": "degrees_north", "axis": "Y"},
    "lon": {"standard_name": "longitude", "units": "degrees_east", "axis": "X"},
    "elevation": {"units": "m", "positive": "up", "axis": "Z"},
    "hg_lat": {"long_name": "Heliographic latitude", "units": "degrees"},
    "hg_lon": {
        "long_name": "Heliographic longitude",
        "units": "degrees",
        "positive": "west",
    },
    "hpy": {"standard_name": "projection_y_coordinate", "units": "arcsec", "axis": "Y"},
    "hpx": {"standard_name": "projection_x_coordinate", "units": "arcsec", "axis": "X"},
}
_POSITIONS = {
    name for names in (*FRAMES.values(), *GRID_AXES.values()) for name in names
}
_COORDS = {"time", "platform", "_key"} | _POSITIONS
_REQUIRED = ("dataset_id", "title", "license", "primary", "sampling")
_RANGES = {
    "lat": (-90, 90, "[-90, 90]"),
    "lon": (-180, np.nextafter(180, 0), "[-180, 180)"),
    "hg_lat": (-90, 90, "[-90, 90]"),
    "hg_lon": (-180, 180, "[-180, 180]"),
    # The deepest earthquakes are near 750 km and L1 is 1.5 million km away.
    # Anything outside is a unit mistake, such as kilometres stored as metres.
    "elevation": (-800e3, 500e6, "[-800 km, 500,000 km], metres expected"),
}


class ContractError(ValueError):
    """The dataset as a whole cannot be stored. Single bad rows are a `Reject`."""

    def __init__(self, dataset: str, problems: list[str]):
        super().__init__(f"{dataset}: " + "; ".join(problems))
        self.dataset = dataset
        self.problems = problems


@dataclass(frozen=True)
class Reject:
    """Rows left out for one reason. A row with several is counted once."""

    column: str
    reason: str
    rows: int
    example: str


def build(decl: Dataset, columns: dict) -> tuple[dict, list[Reject]]:
    """Turn decoded columns into stored ones, setting unusable rows aside.

    `columns` holds one array per declared column that has a source, under its
    stored name. The decoder has already applied `from`, `where` and any joining.
    Everything else in the column table is applied here and only here: `map`,
    `const`, `by_platform`, `missing`, `format`, `scale`, `offset` and `type`.
    Grid batches hold `time`, `platform`, `total` and `count`.

    Times come back as int64 microseconds. Attributes are in `variables(decl)`.
    """
    given = {name for name, column in decl.columns.items() if column.from_}
    if decl.shape == "grid":
        given = given - {"value"} | {"total", "count"}
    problems = [f"column {name!r} was not decoded" for name in given - columns.keys()]
    problems += [f"column {name!r} is not declared" for name in columns.keys() - given]
    sizes = {len(values) for values in columns.values()}
    if len(sizes) > 1:
        problems.append(f"columns differ in length: {sorted(sizes)}")
    if problems:
        raise ContractError(decl.id, sorted(problems))

    n = max(sizes, default=0)
    good = np.ones(n, dtype=bool)
    rejects = []

    def drop(name, bad, reason, raw):
        fresh = bad & good
        if fresh.any():
            example = str(raw[np.flatnonzero(fresh)[0]])
            rejects.append(Reject(name, reason, int(fresh.sum()), example))
            good[fresh] = False

    stored = {}
    # `by_platform` needs the resolved names, so the platform comes first.
    for name in sorted(decl.columns, key=lambda name: name != "platform"):
        if decl.shape == "grid" and name == "value":
            continue
        column = decl.columns[name]
        raw = _raw(column, columns.get(name), stored.get("platform"), n)
        if name == "platform":
            names = [decl.platforms.get(str(value), "") for value in raw]
            stored[name] = np.array(names, dtype="T")
            unknown = {}
            for row, value in enumerate(raw):
                if not names[row]:
                    unknown.setdefault(str(value), []).append(row)
            for rows in unknown.values():
                bad = np.zeros(n, dtype=bool)
                bad[rows] = True
                drop(name, bad, "unknown or disabled platform", raw)
            continue
        kind = column_type(name, column) or _untyped(decl, name, raw)
        stored[name], bad = _convert(decl, name, column, kind, raw)
        if name == "lon":
            # The same meridian, which some feeds write as 180.
            stored[name][stored[name] == 180] = -180
        drop(name, bad, f"{name} is not a valid {kind}", raw)
        if name == "time":
            drop(name, stored[name] == OPEN, "time is missing", raw)
    for name, bad, reason in _misplaced(stored):
        drop(name, bad, reason, stored[name])

    if decl.shape == "grid":
        axes = grid_axes(decl)
        size = (n, *(len(values) for values in axes.values()))
        for name, dtype in (("total", "float64"), ("count", "int64")):
            values = np.asarray(columns[name], dtype=dtype)
            if values.shape != size:
                raise ContractError(
                    decl.id, [f"{name} has shape {values.shape}, the grid needs {size}"]
                )
            stored[name] = values
        stored = {name: values[good] for name, values in stored.items()} | axes
    else:
        stored = {name: values[good] for name, values in stored.items()}
        stored["_key"] = key_hash(stored, decl.key)
    check(to_xarray(stored, variables(decl), attributes(decl)))
    return stored, rejects


def check(ds: xr.Dataset) -> None:
    """Raise a ContractError naming every reason the dataset cannot be stored."""
    name = ds.attrs.get("dataset_id") or "dataset without an id"
    shape, frame = ds.attrs.get("shape"), ds.attrs.get("frame")
    problems = []
    if frame not in FRAMES:
        problems.append(f"frame must be one of {list(FRAMES)}, not {frame!r}")
    if shape not in ("rows", "grid"):
        problems.append(f"shape must be 'rows' or 'grid', not {shape!r}")
    if shape == "grid" and frame == "space":
        problems.append("a grid needs frame 'earth' or 'sun'")
    if problems:
        raise ContractError(name, problems)

    if ds.attrs.get("Conventions") != CONVENTIONS:
        problems.append(f"Conventions must be {CONVENTIONS}")
    problems += [f"missing attribute {k}" for k in _REQUIRED if not ds.attrs.get(k)]

    required = GRID_AXES[frame] if shape == "grid" else FRAMES[frame]
    if wrong := sorted((_POSITIONS - set(required)) & ds.variables.keys()):
        problems.append(f"a {frame} {shape} dataset cannot carry {wrong}")
    for column in ("time", "platform", *required):
        if column not in ds.variables:
            problems.append(f"missing {column}")
    if shape == "grid":
        problems += _grid_problems(ds, required)
    elif (primary := ds.attrs.get("primary")) and primary not in ds.variables:
        problems.append(f"primary column {primary!r} does not exist")

    if "platform" in ds.variables and (ds["platform"].values.astype("T") == "").any():
        problems.append("platform contains empty names")
    for column, var in ds.variables.items():
        if column in ("time", "end") or var.dtype.kind == "M":
            problems += _time_problems(column, var)
    if "time" in ds.variables and (_microseconds(ds["time"]) == OPEN).any():
        problems.append("time contains missing values")
    for column, var in ds.variables.items():
        problems += _variable_problems(column, var)

    positions = {
        c: ds[c].values
        for c in _RANGES
        if c in ds.variables and ds[c].dtype.kind in "fiu"
    }
    # Latitude and longitude of a grid are axes, not pairs.
    if shape == "rows":
        positions |= {
            c: _microseconds(ds[c]) for c in ("time", "end") if c in ds.variables
        }
    problems += [reason for _, bad, reason in _misplaced(positions) if bad.any()]
    if problems:
        raise ContractError(name, problems)


def key_hash(columns: dict, names: list[str]) -> np.ndarray:
    """Identify each row by its key columns, the same on every run and machine."""
    parts = []
    for name in names:
        values = np.asarray(columns[name])
        if values.dtype.kind in "OUT":
            # The length keeps ("ab", "c") and ("a", "bc") apart.
            text = [str(value).encode() for value in values]
            parts.append([len(t).to_bytes(4, "little") + t for t in text])
            continue
        if values.dtype.kind == "f":
            values = np.where(np.isnan(values), np.nan, values + 0.0).astype("<f8")
        elif values.dtype.kind == "M":
            values = values.astype("datetime64[us]").astype("<i8")
        else:
            values = values.astype("<i8")
        raw = values.tobytes()
        parts.append([raw[i : i + 8] for i in range(0, len(raw), 8)])
    digests = (blake2b(b"".join(row), digest_size=8).digest() for row in zip(*parts))
    return np.frombuffer(b"".join(digests), dtype="<i8").astype("int64")


def column_type(name: str, column: Column) -> str | None:
    """float64, int64, bool, string or time. None when only the data can tell."""
    if name in ("time", "end") or column.format:
        return "time"
    if name in FIXED:
        return "float64"
    if name in ("platform", "instrument"):
        return "string"
    return column.type or ("float64" if column.units else None)


def variables(decl: Dataset) -> dict[str, dict]:
    """The attributes each stored variable carries."""
    result = {}
    for name, column in decl.columns.items():
        attrs = {"long_name": column.name or name.replace("_", " ").capitalize()}
        if name in FIXED:
            attrs = dict(FIXED[name])
        elif column_type(name, column) == "time":
            attrs |= _TIME
        elif column.units:
            attrs["units"] = column.units
        if name == "elevation":
            attrs["vertical_datum"] = column.datum or "unspecified"
            attrs["standard_name"] = (
                "height_above_reference_ellipsoid"
                if column.datum == "WGS84"
                else "altitude"
            )
        result[name] = attrs
    if decl.shape == "rows":
        return result | {"_key": {}}
    count = {"long_name": "Observations in the cell", "units": "1"}
    axes = {name: dict(FIXED[name]) for name in GRID_AXES[decl.frame]}
    return result | axes | {"total": dict(result["value"]), "count": count}


def attributes(decl: Dataset) -> dict:
    """The declared attributes of a dataset. The lake adds what it has counted."""
    return {
        "Conventions": CONVENTIONS,
        "dataset_id": decl.id,
        "title": decl.title,
        "frame": decl.frame,
        "shape": decl.shape,
        "primary": decl.primary,
        "key": list(decl.key),
        "license": decl.license,
        "attribution": decl.attribution,
        "url": decl.url,
        "sampling": json.dumps(decl.sampling, sort_keys=True),
        "discards": decl.discards,
    }


def to_xarray(
    columns: dict, variables: dict[str, dict], attributes: dict
) -> xr.Dataset:
    """Assemble stored arrays, decoding only the times that use the one encoding."""
    axes = GRID_AXES[attributes["frame"]] if attributes["shape"] == "grid" else None
    coords, data = {}, {}
    for name, values in columns.items():
        attrs, encoding = dict(variables.get(name, {})), {}
        if attrs.get("units") == EPOCH_UNITS:
            encoding = {key: attrs.pop(key) for key in _TIME} | {"dtype": "int64"}
            values = values.astype("datetime64[us]")
        if axes is None:
            dims = ("obs",)
        elif name in axes:
            dims = (name,)
        else:
            dims = ("time", *axes)[: np.ndim(values)]
        target = coords if name in _COORDS else data
        target[name] = xr.Variable(dims, values, attrs, encoding)
    return xr.Dataset(data, coords, attributes)


def grid_axes(decl: Dataset) -> dict[str, np.ndarray]:
    """Ascending cell centres, fixed by the manifest."""
    west, south, east, north = decl.grid.bounds
    y, x = GRID_AXES[decl.frame]
    rows, cols = decl.grid.shape
    return {
        y: south + (np.arange(rows) + 0.5) * (north - south) / rows,
        x: west + (np.arange(cols) + 0.5) * (east - west) / cols,
    }


def wrap_longitude(lon) -> np.ndarray:
    """Map any longitude to [-180, 180). Sources disagree on where 180 belongs."""
    wrapped = (np.asarray(lon, dtype=float) + 180) % 360 - 180
    # A tiny negative offset can round up to exactly 180 after the modulo.
    return np.where(wrapped >= 180, -180.0, wrapped)


def _raw(column, values, platforms, n):
    """One value per row before conversion, with codes already translated."""
    if not column.from_:
        fill = None if column.missing else column.const
        values = np.full(n, fill, dtype=object)
    if column.map:
        values = np.array([column.map.get(str(v), v) for v in values], dtype=object)
    if column.by_platform:
        pairs = zip(platforms, values)
        values = [column.by_platform.get(str(p), v) for p, v in pairs]
        values = np.array(values, dtype=object)
    return values if isinstance(values, np.ndarray) else np.array(values, dtype=object)


def _untyped(decl, name, raw):
    """Text and flags need no declaration. A number without units is ambiguous."""
    inferred = pd.api.types.infer_dtype(raw, skipna=True)
    if inferred in ("string", "empty"):
        return "string"
    if inferred == "boolean":
        return "bool"
    raise ContractError(
        decl.id,
        [f"{name} holds {inferred} values but declares no units. Add units or a type"],
    )


def _blank(raw):
    text = np.array([str(value).strip() == "" for value in raw], dtype=bool)
    return text | pd.isna(pd.Series(raw, dtype=object)).to_numpy()


def _convert(decl, name, column, kind, raw):
    """Return the typed array and a mask of the values that could not be read."""
    if kind == "time":
        return _times(decl, name, column.format, raw)
    if kind == "string":
        blank = _blank(raw)
        text = ["" if b else str(v) for v, b in zip(raw, blank)]
        return np.array(text, dtype="T"), np.zeros(len(raw), bool)
    if kind == "bool":
        values = pd.Series(raw, dtype=object)
        known = values.isin([True, False])
        return values.where(known, False).to_numpy(bool), ~known.to_numpy()
    if raw.dtype.kind in "iu" and kind == "int64" and column.scale == 1:
        return raw.astype("int64") + int(column.offset), np.zeros(len(raw), bool)
    values = _numbers(raw)
    bad = ~np.isfinite(values)
    if bad.any():
        # A literal "NaN" in a text feed is a missing number, not a broken one.
        literal = np.array([str(v).strip().lower() == "nan" for v in raw], bool)
        bad &= ~(_blank(raw) | literal)
    values = values * column.scale + column.offset
    if kind == "float64":
        return values, bad
    bad = ~np.isfinite(values) | (np.round(values) != values)
    return np.where(bad, 0, values).astype("int64"), bad


def _numbers(raw):
    if raw.dtype.kind in "iuf":
        return raw.astype("float64")
    numbers = pd.to_numeric(pd.Series(raw, dtype=object), errors="coerce")
    return numbers.to_numpy("float64", na_value=np.nan)


def _times(decl, name, format, raw):
    if raw.dtype.kind == "M":
        return raw.astype("datetime64[us]").astype("int64"), np.zeros(len(raw), bool)
    blank = _blank(raw)
    if format in EPOCH_FORMATS:
        micros = np.round(_numbers(raw) * EPOCH_FORMATS[format])
        bad = ~np.isfinite(micros)
        return np.where(
            bad, OPEN, np.where(bad, 0, micros).astype("int64")
        ), bad & ~blank
    if pd.api.types.infer_dtype(raw, skipna=True) not in ("string", "empty"):
        problem = (
            f"{name} must hold datetime64 or text, not {raw.dtype}. For numbers "
            f"since 1970 set format to one of {list(EPOCH_FORMATS)}"
        )
        raise ContractError(decl.id, [problem])
    values = pd.Series(np.where(blank, None, raw), dtype=object)
    parsed = pd.to_datetime(
        values, format=format or "ISO8601", utc=True, errors="coerce"
    )
    naive = parsed.dt.tz_localize(None).to_numpy()
    micros = naive.astype("datetime64[us]").astype("int64")
    return micros, (micros == OPEN) & ~blank


def _misplaced(columns: dict) -> Iterator[tuple[str, np.ndarray, str]]:
    """Find rows that would plot in the wrong place or at the wrong time."""
    for name, (low, high, words) in _RANGES.items():
        if name in columns:
            values = columns[name]
            # NaN compares false, so an unknown value is never out of range.
            yield name, (values < low) | (values > high), f"{name} outside {words}"
    if "time" not in columns:
        return
    for lat, lon in (("lat", "lon"), ("hg_lat", "hg_lon")):
        if lat in columns and lon in columns:
            half = np.isnan(columns[lat]) != np.isnan(columns[lon])
            yield lat, half, f"only one of {lat} and {lon} is known"
    if "end" in columns:
        end = columns["end"]
        yield "end", (end != OPEN) & (end < columns["time"]), "end is earlier than time"


def _microseconds(var) -> np.ndarray:
    values = var.values
    if values.dtype.kind == "M":
        values = values.astype("datetime64[us]").astype("int64")
    return values


def _time_problems(name, var):
    facts = {**var.encoding, **var.attrs}
    stored = np.dtype(var.encoding.get("dtype", var.dtype))
    if (
        stored != np.int64
        or facts.get("units") != EPOCH_UNITS
        or facts.get("calendar") != CALENDAR
    ):
        found = f"{stored} {facts.get('units')!r}"
        rule = f"int64 {EPOCH_UNITS!r} in the {CALENDAR} calendar"
        return [f"{name} must be stored as {rule}, not {found}"]
    return []


def _variable_problems(name, var):
    problems = []
    fixed = FIXED.get(name, {})
    if name not in ("time", "end"):
        problems = [
            f"{name}.{key} must be {value!r}"
            for key, value in fixed.items()
            if var.attrs.get(key) != value
        ]
        if fixed and var.dtype != np.float64:
            problems.append(f"{name} must be float64, not {var.dtype}")
    if name == "elevation" and var.attrs.get("vertical_datum") not in DATUMS:
        problems.append(f"elevation.vertical_datum must be one of {list(DATUMS)}")
    if name == "_key":
        return problems if var.dtype == np.int64 else ["_key must be int64"]
    if var.dtype.kind not in "bMOUT" and var.dtype not in (np.float64, np.int64):
        problems.append(
            f"{name} must be float64, int64, bool or string, not {var.dtype}"
        )
    if var.dtype.kind in "fiu" and not fixed and not var.attrs.get("units"):
        problems.append(f"{name} has no units. Use '1' if it is dimensionless")
    return problems


def _grid_problems(ds, axes):
    problems = []
    if ds.attrs.get("primary") != "value":
        problems.append("the primary column of a grid must be 'value'")
    # The store keeps total and count. A reader may have divided them already.
    stored = [name for name in ("total", "count", "value") if name in ds.variables]
    if "value" not in stored and len(stored) < 2:
        problems.append("a grid needs total and count")
    for name in stored:
        if ds[name].dims != ("time", *axes):
            problems.append(f"{name} must have dimensions {('time', *axes)}")
    for name in axes:
        if name in ds.variables and (np.diff(ds[name].values) <= 0).any():
            problems.append(f"{name} must be ascending")
    return problems
