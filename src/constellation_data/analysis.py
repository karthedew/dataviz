"""Read the inputs of an analysis from one immutable snapshot."""

from datetime import datetime
from typing import TYPE_CHECKING

import xarray as xr

from constellation_insights.science.analysis import context_window

from . import volcanology

if TYPE_CHECKING:
    from .storage.store import Atlas


def groups(atlas: Atlas) -> list[str]:
    """Discover raw and derived inputs from manifests in this exact revision."""
    import zarr

    root = zarr.open_group(atlas.session.store, mode="r", use_consolidated=False)
    return sorted(
        {*root.attrs.get("inputs", {}), *(p["group"] for p in atlas.products())}
    )


def context_data(
    atlas: Atlas,
    paths: list[str],
    start: datetime,
    end: datetime,
    *,
    body: str | None = None,
    summit: dict | None = None,
    radius_km: int = 25,
) -> dict[str, xr.Dataset]:
    """Keep independent xarray axes intact for inspection, models and explicit joins."""
    atlas.prefetch(
        path
        for path in paths
        if not (summit and path in {"volcanology/fire", "volcanology/earthquake"})
    )
    tables = {}
    for path in paths:
        if summit and path in {"volcanology/fire", "volcanology/earthquake"}:
            data = atlas.volcano_observations(path.split("/")[1])
            ds = volcanology.nearby(data, summit, radius_km)
        else:
            ds = atlas.read(path)
        if summit and path == "volcanology/reports":
            ds = ds.isel(report=ds.volcano == summit["id"])
        if body and path in {"orbits", "operations", "stations"}:
            for field in ("satellite", "body", "station"):
                if field in ds.coords:
                    ds = ds.isel({ds[field].dims[0]: ds[field] == body})
        tables[path] = context_window(ds, start, end)
    return tables
