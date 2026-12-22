"""Airport temperature reports and comparisons for the selected publication."""

import json
from functools import lru_cache
from html import escape

import marimo as mo
import pandas as pd

from constellation_insights.science.findings import weather as finding
from constellation_insights.science.stories import weekly_story
from notebooks.shared import publication


@lru_cache(maxsize=4)
def _sample(path, modified, size):
    # File identity invalidates the cache when a refreshed sample replaces this one.
    document = json.loads(path.read_bytes())
    reports = _reports(pd.DataFrame(document.pop("records")))
    return document, reports


def _reports(rows):
    rows["time"] = pd.to_datetime(rows.time, utc=True, format="ISO8601")
    rows = rows.sort_values("time", kind="stable", ignore_index=True)
    rows["report_id"] = rows.label + "/" + rows.time.astype(str)
    if rows.report_id.duplicated().any():
        raise ValueError("Weather reports must have one record per station and time")
    return rows


def load(root, start, end):
    """Read only this subject; the calendar uses an exclusive end."""
    if (atlas := publication.selected(start, end)) is not None:
        temperatures = atlas.study("weather")
        return (
            dict(temperatures.attrs, snapshot=atlas.snapshot),
            _reports(temperatures.to_dataframe().reset_index(drop=True)),
        )
    path = root / "data/samples/weather.json"
    stat = path.stat()
    source, rows = _sample(path, stat.st_mtime_ns, stat.st_size)
    return source.copy(), rows.loc[(rows.time >= start) & (rows.time < end)].copy()


def describe(rows):
    """Readable fields preserve the sampled report, rather than implying live weather."""
    rows = rows.copy()
    rows["Airport"] = rows.label
    rows["Observed (UTC)"] = rows.time.dt.strftime("%d %b %Y · %H:%M")
    rows["Temperature (°C)"] = rows.value
    rows["Location"] = [
        f"{abs(lat):.2f}° {'N' if lat >= 0 else 'S'}, "
        f"{abs(lon):.2f}° {'E' if lon >= 0 else 'W'}"
        for lat, lon in zip(rows.lat, rows.lon, strict=True)
    ]
    rows["title"] = "Airport " + rows.label
    rows["summary"] = [
        f"Air temperature was {value:g} °C, "
        + (
            f"{abs(value):g} °C below freezing."
            if value < 0
            else "at or above freezing."
        )
        for value in rows.value
    ]
    rows["Source"] = "Iowa State IEM · METAR sample"
    return rows


def latest(rows):
    """One latest report per airport; retain its original linked identity."""
    return rows.drop_duplicates("label", keep="last").sort_values("value")


def records(rows):
    """Adapt the table to the existing, tested scientific comparison functions."""
    frame = rows[["time", "label", "value", "lat", "lon"]].copy()
    frame["time"] = (frame.time - pd.Timestamp(0, tz="UTC")) // pd.Timedelta("1ms")
    return frame.to_dict("records")


def comparisons(rows):
    """Report-weighted latitude quantiles and airport-relative solar-hour medians."""
    frame = rows.copy()
    labels = ("60–90° N", "30–60° N", "0–30° N", "0–30° S", "30–60° S", "60–90° S")
    frame["band"] = [
        2 - min(2, int(abs(lat) // 30)) if lat >= 0 else 3 + min(2, int(abs(lat) // 30))
        for lat in frame.lat
    ]
    if len(frame):
        utc_hours = (frame.time - frame.time.dt.normalize()).dt.total_seconds() / 3600
        frame["solar_bin"] = ((utc_hours + frame.lon / 15) % 24 // 4).astype(int)
        frame["departure"] = frame.value - frame.groupby("label").value.transform(
            "median"
        )
    else:
        frame["solar_bin"] = pd.Series(dtype=int)
        frame["departure"] = pd.Series(dtype=float)
    groups = []
    for band, label in enumerate(labels):
        subset = frame.loc[frame.band == band]
        groups.append(
            {
                "label": label,
                "count": len(subset),
                "quantiles": subset.value.quantile([0.1, 0.5, 0.9]).tolist()
                if len(subset)
                else [],
                "cycle": [
                    None
                    if (
                        values := subset.loc[subset.solar_bin == hour, "departure"]
                    ).empty
                    else float(values.median())
                    for hour in range(6)
                ],
            }
        )
    return groups


def bars(title, labels, values, *, unit="", note=""):
    """Small readable bars with a shared scale and text values, including empty data."""
    maximum = max([abs(value) for value in values] + [1])
    items = "".join(
        '<div style="display:grid;grid-template-columns:minmax(85px,1fr) 3fr 70px;gap:12px;align-items:center;margin:10px 0">'
        f'<span>{escape(str(label))}</span><span style="background:#ffffff09;border-radius:4px">'
        f'<i style="display:block;height:9px;width:{100 * abs(value) / maximum:.2f}%;background:#59c8ff;border-radius:4px"></i></span>'
        f'<span style="text-align:right;font-variant-numeric:tabular-nums">{value:,.1f}</span></div>'
        for label, value in zip(labels, values, strict=True)
    )
    return mo.Html(
        f'<section style="font:13px/1.5 system-ui"><h3 style="margin:0 0 6px">{escape(title)}</h3>'
        f'<p style="color:#a8b5c8;margin:0">{escape(unit)}</p>{items or "<p>No reports in this range.</p>"}'
        f'<p style="color:#a8b5c8">{escape(note)}</p></section>'
    )


def latitude_plot(groups):
    ticks = [value for group in groups for value in group["quantiles"]]
    low, high = (min(ticks), max(ticks)) if ticks else (-1, 1)
    width = max(high - low, 1)
    body = []
    for group in groups:
        quantiles = group["quantiles"]
        if quantiles:
            left, center, right = quantiles
            plot = (
                f'<span style="position:absolute;left:{100 * (left - low) / width:.2f}%;width:{100 * (right - left) / width:.2f}%;top:10px;height:7px;background:#59c8ff55;border-radius:4px"></span>'
                f'<b style="position:absolute;left:{100 * (center - low) / width:.2f}%;top:6px;width:3px;height:15px;background:#59c8ff"></b>'
            )
            value = f"{center:.1f}°"
        else:
            plot, value = "", "—"
        body.append(
            f'<div style="display:grid;grid-template-columns:78px 1fr 54px 48px;gap:12px;align-items:center;padding:5px 0">'
            f'<span>{group["label"]}</span><span style="position:relative;height:28px" title="10th–90th percentile">{plot}</span>'
            f'<span style="text-align:right">{value}</span><span style="text-align:right;color:#a8b5c8">{group["count"]:,}</span></div>'
        )
    return mo.Html(
        '<section style="font:13px/1.5 system-ui"><h3 style="margin:0 0 6px">Air temperature by latitude</h3>'
        f'<p style="color:#a8b5c8">Median and 10th–90th percentiles · °C · scale {low:.1f} to {high:.1f}</p>'
        + "".join(body)
        + '<p style="color:#a8b5c8">Every report has equal weight. Station density and reporting frequency vary by latitude.</p></section>'
    )


def cycle_plot(groups):
    head = "".join(
        f'<th style="padding:8px 3px">{hour:02d}–{hour + 4:02d}</th>'
        for hour in range(0, 24, 4)
    )
    body = []
    for group in groups:
        cells = []
        for value in group["cycle"]:
            if value is None:
                cells.append('<td style="padding:10px 3px">—</td>')
            else:
                rgb = "89,200,255" if value < 0 else "255,153,105"
                alpha = min(0.6, 0.08 + abs(value) / 12)
                cells.append(
                    f'<td style="padding:10px 3px;background:rgba({rgb},{alpha:.2f})">{value:+.1f}</td>'
                )
        body.append(
            f'<tr><th style="text-align:left;padding-right:12px">{group["label"]}</th>{"".join(cells)}</tr>'
        )
    return mo.Html(
        '<section style="font:13px/1.5 system-ui"><h3 style="margin:0 0 6px">Daily temperature cycle</h3>'
        '<p style="color:#a8b5c8">Difference from each airport’s median · °C</p>'
        f'<table style="width:100%;text-align:center;border-spacing:3px;font-variant-numeric:tabular-nums"><thead><tr><th>Latitude</th>{head}</tr></thead><tbody>{"".join(body)}</tbody></table>'
        '<p style="color:#a8b5c8">Local mean solar hours from longitude. Blue is cooler, orange is warmer; dashes mark gaps.</p></section>'
    )


def chapters(rows):
    if rows.empty:
        return [], None
    source = records(rows)
    story = weekly_story("weather", source)
    return story["chapters"], finding(source)
