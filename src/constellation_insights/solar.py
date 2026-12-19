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
    "kp": ("interval", "time", {"time": "utc", "kp": "Kp"}),
    "kp_3h": ("interval", "time", {"time": "utc", "kp": "Kp"}),
    "kp_outlook": ("day", "date", {"date": "date", "kp": "Kp"}),
    "kp_forecast": (
        "day",
        "date",
        {"date": "date", "kp": "Kp", "product": "str", "issued": "utc"},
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


def _kp_tables(data, forecast):
    end = _utc(data["end"])
    measured = []
    for stamp, kp in data.get("observed", {}).items():
        if not (
            end - timedelta(days=7) <= _utc(stamp) <= end - timedelta(hours=3)
            and 0 <= kp <= 9
        ):
            raise ValueError("Invalid measured Kp interval")
        measured.append({"time": stamp, "kp": kp})

    def check(kp, issued):
        if not 0 <= kp <= 9 or not issued or _utc(issued) > end:
            raise ValueError("Invalid or future Kp forecast")

    # Keep both original products, including overlapping dates. Only the cards
    # collapse the forecast to one maximum per day and stop after seven days.
    near = {day["date"]: day["kp"] for day in forecast["days"]}
    intervals = []
    for stamp, kp in forecast.get("kp_intervals", {}).items():
        check(kp, forecast.get("kp_issued"))
        time = _utc(stamp)
        if time.hour % 3 or time.minute or time.second or time.microsecond:
            raise ValueError("Invalid three-hour Kp forecast interval")
        intervals.append({"time": stamp, "kp": kp})
    peaks = data.get("outlook", {})
    outlook = []
    for day, kp in peaks.items():
        if kp is not None:
            check(kp, data.get("issued"))
            outlook.append({"date": day, "kp": kp})
    days = []
    for offset in range(7):
        day = (end.date() + timedelta(days=offset)).isoformat()
        value, issue, product = near.get(day), forecast.get("kp_issued"), "3-day"
        if value is None:
            value = peaks.get(day)
            issue, product = data.get("issued"), "27-day"
        if value is not None:
            check(value, issue)
        days.append(
            {
                "date": day,
                "kp": value,
                "issued": issue if value is not None else None,
                "product": product if value is not None else None,
            }
        )
    return {
        "kp": {"end": data["end"], "rows": measured},
        "kp_forecast": {"end": data["end"], "rows": days},
        "kp_3h": {"issued": forecast.get("kp_issued"), "rows": intervals},
        "kp_outlook": {"issued": data.get("issued"), "rows": outlook},
    }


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
            **{k: v for k, v in forecast.items() if k not in ("days", "kp_intervals")},
            "rows": forecast["days"],
        },
    }
    if doc.get("geomagnetic") or forecast.get("kp_intervals"):
        parts.update(
            _kp_tables(doc.get("geomagnetic") or {"end": doc["end"]}, forecast)
        )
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


def kp_model(data: dict[str, xr.Dataset]) -> dict:
    if "start" in data["kp"].attrs:
        # Fixed historical charts end at the selected bound, not at the end
        # of a forecast that could extend weeks beyond it.
        return {
            **data["kp"].attrs,
            "observed": _rows("kp", data["kp"]),
            "days": [],
        }
    days = _rows("kp_forecast", data["kp_forecast"])
    return {
        "observed": _rows("kp", data["kp"]),
        "days": days,
        "intervals": _rows("kp_3h", data["kp_3h"]) if "kp_3h" in data else [],
        "outlook": _rows("kp_outlook", data["kp_outlook"])
        if "kp_outlook" in data
        else [day for day in days if day["product"] == "27-day"],
        "end": data["kp"].attrs["end"],
    }


def wind_model(data: dict[str, xr.Dataset], end: str, period=None) -> dict:
    """Bin independently on the published UTC week, even when a feed starts late."""
    from .analysis import aggregate, select

    stop = _utc(end)
    start = stop - timedelta(days=7)
    if period:
        start, stop = [
            datetime.fromtimestamp(period[k] / 1000, UTC).replace(tzinfo=None)
            for k in ("start", "end")
        ]
    step = 600_000
    first = int(np.datetime64(start, "ms").astype(int))
    model = {"start": first - first % step, "step": step}
    for key, field in (("solar_wind", "speed"), ("imf_bz", "bz")):
        if key in data:
            rows = select(data[key], start, stop)
            bins = aggregate(rows, start, stop, "10min", "mean")
            model[field] = [float(v) if np.isfinite(v) else None for v in bins.value]
    return model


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
