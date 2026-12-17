"""Solar event positions are independent of the disk-integrated GOES XRS series."""

import json
from datetime import UTC, datetime, timedelta

import numpy as np
import xarray as xr

# Use dedicated axes for individual flares, dated regional reports and valid days.
# Empty strings, NaT and NaN encode absent values, including unlocated flares.
_TABLES = {
    "flares": (
        "flare",
        "peak",
        {
            "id": "str",
            "start": "utc",
            "peak": "utc",
            "end": "utc",
            "class": "str",
            "observatory": "str",
            "region": "str",
            "region_time": "utc",
            "position_source": "str",
            "location": "str",
            "lat": "deg",
            "lon": "deg",
            "source_url": "str",
        },
    ),
    "regions": (
        "report",
        "time",
        {
            "id": "str",
            "time": "utc",
            "location": "str",
            "lat": "deg",
            "lon": "deg",
            "area": "millionths of a solar hemisphere",
            "spots": "spots",
            "magnetic": "str",
            "classification": "str",
        },
    ),
    "forecast": (
        "day",
        "date",
        {
            "date": "date",
            "c": "%",
            "m": "%",
            "x": "%",
            "proton": "%",
            "kp": "Kp",
        },
    ),
}
GROUPS = tuple(f"solar/{name}" for name in _TABLES)


def _utc(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("Solar event times require a UTC offset")
    return stamp.astimezone(UTC).replace(tzinfo=None)


def _position(row):
    lat, lon = row["lat"], row["lon"]
    if lat is None and lon is None:
        return False
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Invalid heliographic coordinates")
    return True


def payloads(doc: dict) -> dict[str, bytes]:
    """Validate cross-references before staging any solar group."""
    start, end = _utc(doc["start"]), _utc(doc["end"])
    # A catalog that was last read before the week ended stops there.
    if not start < end <= start + timedelta(days=7):
        raise ValueError("Expected a flare catalog of seven days or less")
    if not doc["sources"] or any(
        not s["name"] or not s["url"].startswith("https://") for s in doc["sources"]
    ):
        raise ValueError("Expected HTTPS sources for solar reports")
    reports = {}
    for row in doc["regions"]:
        key = (row["id"], _utc(row["time"]))
        if not row["id"] or key in reports or not _position(row):
            raise ValueError("Invalid or duplicate solar region report")
        if any(row[k] is not None and row[k] < 0 for k in ("area", "spots")):
            raise ValueError("Invalid sunspot measurement")
        reports[key] = row
    ids = set()
    for row in doc["events"]:
        peak = _utc(row["peak"])
        if (
            not row["id"]
            or row["id"] in ids
            or not row["class"]
            or not start <= peak < end
            or _utc(row["start"]) > peak
            or (row["end"] is not None and _utc(row["end"]) < peak)
            or not row["source_url"].startswith("https://")
        ):
            raise ValueError("Invalid solar flare event")
        ids.add(row["id"])
        source = row["position_source"]
        if source not in (None, "event", "optical", "region") or _position(row) != bool(
            source
        ):
            raise ValueError("Missing or inconsistent flare position source")
        if row["region_time"] or source == "region":
            report_time = _utc(row["region_time"]) if row["region_time"] else None
            report = reports.get((row["region"], report_time))
            if report is None or abs(report_time - peak) > timedelta(days=1):
                raise ValueError("Missing contemporaneous solar region report")
            if source == "region" and any(row[k] != report[k] for k in ("lat", "lon")):
                raise ValueError("Region estimate disagrees with reference position")
    forecast = doc["forecast"]
    for field in ("issued", "kp_issued"):
        if forecast.get(field):
            _utc(forecast[field])
    dates = [day["date"] for day in forecast["days"]]
    if dates != sorted(set(dates)):
        raise ValueError("Forecast dates must be unique and ordered")
    for day in forecast["days"]:
        for k in ("c", "m", "x", "proton", "kp"):
            value = day[k]
            if value is not None and (
                not 0 <= value <= (9 if k == "kp" else 100)
                or not forecast.get("kp_issued" if k == "kp" else "issued")
            ):
                raise ValueError(f"Invalid or undated solar forecast {k}")
    meta = {key: doc[key] for key in ("start", "end", "description", "sources")}
    parts = {
        "flares": {**meta, "rows": doc["events"]},
        "regions": {**meta, "rows": doc["regions"]},
        "forecast": {
            "sources": doc["sources"],
            **{k: v for k, v in forecast.items() if k != "days"},
            "rows": forecast["days"],
        },
    }
    return {
        f"solar/{name}": json.dumps(data, allow_nan=False, sort_keys=True).encode()
        for name, data in parts.items()
    }


def dataset(group: str, doc: dict) -> xr.Dataset:
    dim, key, fields = _TABLES[group.split("/")[1]]
    rows = doc["rows"]
    columns = {}
    for field, kind in fields.items():
        values = [row[field] for row in rows]
        attrs = {}
        if kind == "str":
            data = np.array([v or "" for v in values], dtype="T")
        elif kind == "utc":
            data = np.array(
                [_utc(t) if t else None for t in values], dtype="datetime64[us]"
            )
        elif kind == "date":
            data = np.array(values, dtype="datetime64[us]")
        else:
            data = np.array(values, dtype=float)
            attrs["units"] = kind
            if kind == "deg":
                attrs["positive"] = "west" if field == "lon" else "north"
        columns[field] = (dim, data, attrs)
    return (
        xr.Dataset(columns, attrs={k: v for k, v in doc.items() if k != "rows"})
        .set_coords(key)
        .sortby(key)
    )


def _rows(name: str, ds: xr.Dataset) -> list[dict]:
    dim, _, fields = _TABLES[name]
    rows = [{} for _ in range(ds.sizes[dim])]
    for field, kind in fields.items():
        values = ds[field].values
        if kind in {"utc", "date"}:
            values = values.astype("datetime64[us]")
        for row, value in zip(rows, values.tolist(), strict=True):
            if kind == "str":
                value = value or None
            elif kind == "utc":
                value = value.isoformat() + "Z" if value is not None else None
            elif kind == "date":
                value = value.date().isoformat()
            elif not np.isfinite(value):
                value = None
            row[field] = value
    return rows


def disk_model(data: dict[str, xr.Dataset]) -> dict:
    forecast = data["forecast"]
    return {
        **data["flares"].attrs,
        "events": _rows("flares", data["flares"]),
        "regions": _rows("regions", data["regions"]),
        "forecast": {
            **{k: v for k, v in forecast.attrs.items() if k != "sources"},
            "days": _rows("forecast", forecast),
        },
    }
