"""Queries over one read-only Constellation Insights snapshot."""

from datetime import datetime
from html import escape
from typing import TYPE_CHECKING
from urllib.parse import urlencode

import numpy as np
import pandas as pd
import xarray as xr

if TYPE_CHECKING:
    from ..storage.store import Atlas

STATISTICS = {"Mean": "mean", "Median": "median", "Maximum": "max", "Minimum": "min"}


def _utc(time: datetime) -> pd.Timestamp:
    # marimo datetime inputs are naïve. The notebook labels them as UTC.
    stamp = pd.Timestamp(time)
    return stamp.tz_convert(None) if stamp.tzinfo else stamp


def editor_url(port: str | None, settings: dict) -> str | None:
    """The editor authenticates independently. Never pass credentials or arbitrary hosts."""
    if not port or not port.isascii() or not port.isdecimal() or len(port) > 5:
        return None
    if not 1 <= int(port) <= 65535:
        return None
    query = urlencode({k: v for k, v in settings.items() if v is not None})
    return f"http://127.0.0.1:{int(port)}/?{query}"


def groups(atlas: Atlas) -> list[str]:
    """Discover raw and derived inputs from manifests in this exact revision."""
    import zarr

    root = zarr.open_group(atlas.session.store, mode="r", use_consolidated=False)
    return sorted(
        {*root.attrs.get("inputs", {}), *(p["group"] for p in atlas.products())}
    )


def context_window(ds: xr.Dataset, start: datetime, end: datetime) -> xr.Dataset:
    """Use each table's actual time axis. Static inventories have no time filter."""
    for key in ("time", "peak", "date"):
        if key in ds.coords:
            timestamps = ds.coords[key]
            keep = (timestamps >= _utc(start).to_datetime64()) & (
                timestamps < _utc(end).to_datetime64()
            )
            return ds.isel({timestamps.dims[0]: keep})
    return ds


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
    from . import volcanology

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


def flare_positions(events: xr.Dataset, locations: str) -> xr.Dataset:
    """Match the solar disk's front-hemisphere and location-source controls."""
    if locations not in {"mapped", "event", "region"}:
        return events
    keep = (abs(events.lat) <= 90) & (abs(events.lon) <= 90)
    if locations == "region":
        keep &= events.position_source == "region"
    elif locations == "event":
        keep &= events.position_source != "region"
    return events.isel(flare=keep)


def compare(
    summary: pd.DataFrame,
    tables: dict[str, xr.Dataset],
    start: datetime,
    end: datetime,
    interval: str,
    statistic: str,
) -> pd.DataFrame:
    """Align scalar measurements by UTC bin. Never mix quantities or infer co-location."""
    aligned = summary.copy()
    for path, ds in tables.items():
        if (
            "value" not in ds
            or ds.value.dims != ("obs",)
            or "time" not in ds.coords
            or "unit" not in ds.attrs
        ):
            continue
        other = aggregate(select(ds, start, end), start, end, interval, statistic)
        aligned[f"{path} ({ds.attrs['unit']})"] = other["value"]
        aligned[f"{path} rows"] = other["count"]
    return aligned


def select(
    observations: xr.Dataset,
    start: datetime,
    end: datetime,
    minimum: float | None = None,
) -> xr.Dataset:
    """Select finite values in [start, end), preserving coordinates and metadata."""
    left, right = _utc(start), _utc(end)
    if left >= right:
        raise ValueError("The end of the window must follow its start")
    keep = (observations.time >= left.to_datetime64()) & (
        observations.time < right.to_datetime64()
    )
    keep &= np.isfinite(observations.value)
    if minimum is not None:
        keep &= observations.value >= minimum
    return observations.isel(obs=keep)


def aggregate(
    selected: xr.Dataset,
    start: datetime,
    end: datetime,
    interval: str,
    statistic: str,
) -> pd.DataFrame:
    """Group a selection by UTC clock intervals. Keep empty bins, even at the edges."""
    if statistic not in STATISTICS.values():
        raise ValueError(f"Unknown statistic {statistic!r}")
    left, right = _utc(start), _utc(end)
    if left >= right:
        raise ValueError("The end of the window must follow its start")
    bins = pd.date_range(
        left.floor(interval),
        right,
        freq=interval,
        inclusive="left",
        name="bin_start_utc",
    )
    series = pd.Series(
        selected.value.values, index=pd.DatetimeIndex(selected.time.values)
    )
    grouped = series.groupby(series.index.floor(interval))
    return pd.DataFrame(
        {
            "value": grouped.agg(statistic).reindex(bins),
            "count": grouped.size().reindex(bins, fill_value=0),
        }
    )


def preview(selected: xr.Dataset) -> pd.DataFrame:
    """Give observed values, UTC timestamps and their units stable CSV columns."""
    frame = selected.to_dataframe().reset_index(drop=True)
    frame.insert(0, "time_utc", frame.pop("time"))
    frame.insert(1, "value", frame.pop("value"))
    frame.insert(2, "unit", selected.attrs["unit"])
    return frame


def chart_svg(frame: pd.DataFrame, label: str) -> str:
    """Draw the measured statistic, a fitted trend and counts on a shared UTC axis."""
    if not frame["count"].any():
        return "<p>No matching observations. Widen the time window or lower the minimum.</p>"
    low, high = (
        np.nanmin(frame[["value", "trend"]]),
        np.nanmax(frame[["value", "trend"]]),
    )
    if low == high:
        low, high = low - 0.5, high + 0.5
    peak = frame["count"].max()
    step = 700 / len(frame)
    label = escape(label)
    parts = [
        (
            f'<svg viewBox="0 0 800 265" width="100%" role="img" aria-label="{label} and observation counts by UTC interval" '
            'style="background:#101318;color:#f2f0eb;border-radius:12px;font:12px system-ui" fill="currentColor">'
        ),
        f'<text x="16" y="23">{label}</text>',
        '<text x="16" y="183">Rows</text>',
    ]
    if frame["trend"].notna().any():
        parts.append(
            '<text x="774" y="23" text-anchor="end" fill="#e2c28d">Dashed · fitted trend</text>'
        )
    for i, value in enumerate(np.linspace(high, low, 3)):
        y = 44 + 51 * i
        parts.append(
            f'<text x="64" y="{y + 4}" text-anchor="end" fill="#bec0c7">{value:,.4g}</text>'
            f'<path d="M74 {y}h700" stroke="#353841"/>'
        )
    parts.append(
        f'<text x="64" y="204" text-anchor="end" fill="#bec0c7">{peak:,}</text>'
    )
    parts.append('<path d="M74 231h700" stroke="#353841"/>')
    # A new SVG subpath after each gap prevents lines crossing missing intervals.
    paths = {"value": [], "trend": []}
    move = "M"
    for i, row in enumerate(frame.itertuples()):
        if not row.count:
            move = "M"
            continue
        x = 74 + (i + 0.5) * step
        for field, path in paths.items():
            value = getattr(row, field)
            if np.isfinite(value):
                y = 146 - 102 * (value - low) / (high - low)
                path.append(f"{move}{x:.2f} {y:.2f}")
        move = "L"
        height = 31 * row.count / peak
        point = 146 - 102 * (row.value - low) / (high - low)
        parts.append(
            f'<g fill="#8dc9c7"><title>{row.Index:%b %d %H:%M} UTC · {row.value:,.5g} · {row.count:,} rows</title>'
            f'<circle cx="{x:.2f}" cy="{point:.2f}" r="{min(3, max(1, step / 4)):.1f}"/>'
            f'<rect x="{x - step * 0.4:.2f}" y="{231 - height:.2f}" width="{step * 0.8:.2f}" height="{height:.2f}" opacity=".68"/></g>'
        )
    parts.append(
        f'<path d="{" ".join(paths["value"])}" fill="none" stroke="#8dc9c7" stroke-width="1.5"/>'
    )
    parts.append(
        f'<path d="{" ".join(paths["trend"])}" fill="none" stroke="#e2c28d" stroke-width="2" stroke-dasharray="6 4"/>'
    )
    for i in np.linspace(0, len(frame) - 1, min(5, len(frame)), dtype=int):
        anchor = "start" if i == 0 else "end" if i == len(frame) - 1 else "middle"
        parts.append(
            f'<text x="{74 + (i + 0.5) * step:.2f}" y="251" text-anchor="{anchor}" fill="#bec0c7">{frame.index[i]:%b %d %H:%M}</text>'
        )
    parts.append('<text x="16" y="251">UTC</text></svg>')
    return "".join(parts)
