"""Decode observation fixtures without opening a catalog or storage backend."""

import re
from datetime import UTC, datetime

import numpy as np
import xarray as xr

# Before live publication and example data were separated, four static practice
# cases were also included in the weekly storm group.
PRACTICE_STORMS = frozenset({"cochabamba", "chaco", "parana", "amazonas"})


def utc(value: str) -> datetime:
    """Normalize an offset-qualified source timestamp to a naive UTC datetime."""
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("Observation times must include a UTC offset")
    return stamp.astimezone(UTC).replace(tzinfo=None)


def _check_coords(lat, lon):
    if not (np.all(np.abs(lat) <= 90) and np.all(np.abs(lon) <= 180)):
        raise ValueError("Invalid latitude or longitude")


def observations(doc: dict) -> xr.Dataset:
    rows = doc["records"]
    if not rows:
        raise ValueError("No observations")
    values = np.array([r["value"] for r in rows], dtype=float)
    if not np.isfinite(values).all():
        raise ValueError("Non-finite observation")
    ds = xr.Dataset(
        data_vars={
            "value": (
                "obs",
                values,
                {"units": doc["unit"], "long_name": doc["variable"]},
            ),
            "label": ("obs", np.array([r["label"] for r in rows], dtype="T")),
        },
        coords={
            "time": (
                "obs",
                np.array([utc(r["time"]) for r in rows], dtype="datetime64[us]"),
            )
        },
        attrs={
            k: doc[k]
            for k in (
                "title",
                "agency",
                "source_url",
                "description",
                "variable",
                "unit",
            )
        },
    )
    for field in ("platform", "storm", "event", "body", "instrument"):
        if any(field in r for r in rows):
            labels = np.array([r.get(field) or "" for r in rows], dtype="T")
            ds = ds.assign_coords({field: ("obs", labels)})
    # Keep optional USGS fields aligned with each event through the time sort.
    if any("url" in r for r in rows):
        urls = [r.get("url") or "" for r in rows]
        if any(url and not url.startswith("https://") for url in urls):
            raise ValueError("Expected HTTPS observation URLs")
        ds["url"] = ("obs", np.array(urls, dtype="T"))
    if all(r.get("depth_km") is not None for r in rows):
        depths = np.array([r["depth_km"] for r in rows], dtype=float)
        if not np.isfinite(depths).all():
            raise ValueError("Non-finite earthquake depth")
        ds["depth_km"] = ("obs", depths, {"units": "km", "positive": "down"})
    if any(r["lat"] is not None or r["lon"] is not None for r in rows):
        lat, lon = (np.array([r[k] for r in rows], dtype=float) for k in ("lat", "lon"))
        _check_coords(lat, lon)
        ds = ds.assign_coords(
            lat=("obs", lat, {"units": "degrees_north"}),
            lon=("obs", lon, {"units": "degrees_east"}),
        )
    return ds.sortby("time")


def storm_observations(doc: dict) -> xr.Dataset:
    """Keep case metadata and individual flash coordinates in one group."""
    catalog = doc.get("storms")
    if not isinstance(catalog, list) or not catalog:
        raise ValueError("Missing storm catalog")
    windows = {}
    for item in catalog:
        if not isinstance(item, dict):
            raise TypeError("Invalid storm catalog entry")
        key = item.get("id")
        if not isinstance(key, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_-]*", key
        ):
            raise ValueError("Invalid storm ID")
        if key in windows:
            raise ValueError(f"Duplicate storm ID: {key}")
        if not isinstance(item.get("title"), str) or not item["title"].strip():
            raise ValueError(f"Missing title for storm {key}")
        center = item.get("center")
        if (
            not isinstance(center, list)
            or len(center) != 2
            or not all(type(x) in (float, int) for x in center)
        ):
            raise ValueError(f"Invalid center for storm {key}")
        _check_coords(*center)
        start, end = utc(item["start"]), utc(item["end"])
        if start >= end:
            raise ValueError(f"Invalid time range for storm {key}")
        windows[key] = start, end

    seen = set()
    for row in doc["records"]:
        key = row.get("storm")
        if not isinstance(key, str) or key not in windows:
            raise ValueError(f"Unknown storm ID: {key}")
        start, end = windows[key]
        if not start <= utc(row["time"]) < end:
            raise ValueError(f"Observation outside time range for storm {key}")
        seen.add(key)
    if missing := windows.keys() - seen:
        raise ValueError(f"No observations for storms: {sorted(missing)}")
    ds = observations(doc)
    if "lat" not in ds.coords:
        raise ValueError("Storm observations require latitude and longitude")
    ds.attrs["storms"] = catalog
    return ds


def volcano_reports(doc: dict) -> xr.Dataset:
    """Keep the summit inventory and USGS publication times in the same snapshot."""
    start, end = utc(doc["start"]), utc(doc["end"])
    if start >= end or not doc["volcanoes"]:
        raise ValueError("Invalid volcano catalog or time range")
    ids = set()
    for site in doc["volcanoes"]:
        key = site["id"]
        if key in ids or not re.fullmatch(r"[a-z0-9_-]+", key) or not site["name"]:
            raise ValueError("Invalid or duplicate volcano ID")
        _check_coords(site["lat"], site["lon"])
        ids.add(key)
    reports = doc["reports"]
    times = [utc(r["time"]) for r in reports]
    seen = set()
    for report, time in zip(reports, times, strict=True):
        key = (report["volcano"], report["url"])
        if report["volcano"] not in ids or not start <= time <= end:
            raise ValueError("Unknown volcano or report outside publication window")
        if key in seen or not report["url"].startswith("https://"):
            raise ValueError("Duplicate or invalid volcano notice URL")
        seen.add(key)
    return xr.Dataset(
        data_vars={
            field: (
                "report",
                np.asarray([r.get(field) or "" for r in reports], dtype="T"),
            )
            for field in (
                "title",
                "summary",
                "url",
                "type",
                "notice_id",
                "scope",
                "alert",
                "color",
            )
        },
        coords={
            "time": ("report", np.array(times, dtype="datetime64[us]")),
            "volcano": ("report", np.array([r["volcano"] for r in reports], dtype="T")),
        },
        attrs={k: v for k, v in doc.items() if k != "reports"},
    ).sortby("time")


def orbits(doc: dict) -> xr.Dataset:
    satellites = doc["satellites"]
    ids = [s["id"] for s in satellites]
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate satellite ID")
    tracks = np.asarray([s["positions"] for s in satellites], dtype=float)
    if (
        tracks.shape[-1] != 3
        or not np.isfinite(tracks).all()
        or (tracks[:, :, 2] < 0).any()
    ):
        raise ValueError("Invalid orbit positions")
    _check_coords(tracks[:, :, 1], tracks[:, :, 0])
    step = doc["step_seconds"]
    if step <= 0 or (tracks.shape[1] - 1) * step != 7 * 86400:
        raise ValueError("Expected a complete seven-day orbit window")
    times = np.datetime64(utc(doc["start"])) + np.arange(
        tracks.shape[1]
    ) * np.timedelta64(step, "s")
    dims = ("satellite", "time")
    ds = xr.Dataset(
        data_vars={
            "lon": (dims, tracks[:, :, 0], {"units": "degrees_east"}),
            "lat": (dims, tracks[:, :, 1], {"units": "degrees_north"}),
            "alt": (dims, tracks[:, :, 2], {"units": "km"}),
        },
        coords={"satellite": np.asarray(ids, dtype="T"), "time": times},
        attrs={k: v for k, v in doc.items() if k != "satellites"},
    )
    ds.attrs["catalog"] = [
        {k: v for k, v in s.items() if k != "positions"} for s in satellites
    ]
    for v in ds.data_vars:
        # Overview reads all tracks together. Keep the whole (~260 KiB) week
        # per field together, rather than making 70 tiny S3 requests per field.
        ds[v].encoding["chunks"] = ds[v].shape
    return ds


def ground(doc: dict) -> xr.Dataset:
    rows = doc["stations"]
    lat, lon = (np.array([r[k] for r in rows], dtype=float) for k in ("lat", "lon"))
    _check_coords(lat, lon)
    return xr.Dataset(
        data_vars={"name": ("station", np.array([r["name"] for r in rows], dtype="T"))},
        coords={
            "station": np.array([r["id"] for r in rows], dtype="T"),
            "lat": ("station", lat),
            "lon": ("station", lon),
        },
        attrs={k: v for k, v in doc.items() if k != "stations"},
    )
