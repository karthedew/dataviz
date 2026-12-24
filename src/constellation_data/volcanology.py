"""Regional observation slices and publication-time joins for volcano replays."""

from typing import TYPE_CHECKING

import numpy as np
import xarray as xr

from constellation_insights.geography.places import Place, within

from .storage.samples import utc

if TYPE_CHECKING:
    from .storage.store import Atlas


def sites(atlas: Atlas) -> list[dict]:
    notices = atlas.volcano_reports()
    return notices.attrs["volcanoes"] if notices is not None else []


def nearby(data: xr.Dataset, site: dict, radius_km: float = 25) -> xr.Dataset:
    """Select by great-circle surface distance, including across the antimeridian."""
    if not 0 < radius_km <= 50:
        raise ValueError("Choose a radius in (0, 50] km")
    summit = Place(site.get("name", ""), site["lat"], site["lon"])
    return within(data, summit, radius_km=radius_km)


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
        np.datetime64(utc(notices.attrs[k]), "ms").astype(int) for k in ("start", "end")
    )
    return bool(first <= start and last >= end)
