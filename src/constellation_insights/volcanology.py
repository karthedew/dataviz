"""Regional observation slices and publication-time joins for volcano replays."""

import numpy as np
import xarray as xr

from .store import Atlas, _utc


def sites(atlas: Atlas) -> list[dict]:
    notices = atlas.volcano_reports()
    return notices.attrs["volcanoes"] if notices is not None else []


def nearby(data: xr.Dataset, site: dict, radius_km: float = 25) -> xr.Dataset:
    """Select by great-circle surface distance, including across the antimeridian."""
    if not 0 < radius_km <= 50:
        raise ValueError("Choose a radius in (0, 50] km")
    lat, lon = np.deg2rad([site["lat"], site["lon"]])
    phi = np.deg2rad(data.lat.values)
    delta = np.deg2rad(data.lon.values) - lon
    h = (
        np.sin((phi - lat) / 2) ** 2
        + np.cos(phi) * np.cos(lat) * np.sin(delta / 2) ** 2
    )
    km = 2 * 6371.0088 * np.arcsin(np.sqrt(np.clip(h, 0, 1)))
    return data.assign_coords(distance_km=("obs", km, {"units": "km"})).isel(
        obs=km <= radius_km
    )


def report_rows(notices: xr.Dataset, start: int, end: int) -> list[dict]:
    """Filter on publication time, even when an update describes earlier activity."""
    stamps = notices.time.values.astype("datetime64[ms]").astype("int64")
    fields = {k: notices[k].values.tolist() for k in ("volcano", *notices.data_vars)}
    return [
        {"time": int(time), **{k: v[i] for k, v in fields.items()}}
        for i, time in enumerate(stamps)
        if start <= time <= end
    ]


def report_coverage(notices: xr.Dataset, start: int, end: int) -> bool:
    if "coverage" in notices.attrs:
        return sum(b - a for a, b in notices.attrs["coverage"]) == end - start
    first, last = (
        np.datetime64(_utc(notices.attrs[k]), "ms").astype(int)
        for k in ("start", "end")
    )
    return bool(first <= start and last >= end)
