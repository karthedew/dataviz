"""Time-window analysis of Orbital's irregular observations, independent of the UI."""

from datetime import datetime
from html import escape

import numpy as np
import pandas as pd
import xarray as xr

STATISTICS = {"Mean": "mean", "Median": "median", "Maximum": "max", "Minimum": "min"}


def _utc(time: datetime) -> pd.Timestamp:
    # marimo datetime inputs are naïve. The notebook labels them as UTC.
    stamp = pd.Timestamp(time)
    return stamp.tz_convert(None) if stamp.tzinfo else stamp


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
