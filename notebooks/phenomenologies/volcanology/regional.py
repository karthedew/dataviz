"""Regional sample reads and great-circle cuts, independent of the lakehouse."""

import json
from dataclasses import dataclass
from html import escape
from pathlib import Path

import marimo as mo
import pandas as pd
import xarray as xr

from constellation_insights.science.volcanology import nearby
from constellation_insights.storage.samples import observations, volcano_reports

ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class Sample:
    sites: tuple[dict, ...]
    reports: pd.DataFrame
    thermal: xr.Dataset
    earthquakes: xr.Dataset
    description: str
    start: pd.Timestamp
    end: pd.Timestamp


@dataclass(frozen=True)
class Region:
    site: dict
    radius: int
    thermal: pd.DataFrame
    earthquakes: pd.DataFrame
    reports: pd.DataFrame
    start: pd.Timestamp
    end: pd.Timestamp
    coverage: tuple[pd.Timestamp, pd.Timestamp] | None

    @property
    def readings(self):
        return pd.concat([self.thermal, self.earthquakes], ignore_index=True)


def load(root=ROOT):
    notices = json.loads((root / "data/volcanoes.json").read_bytes())
    volcano_reports(notices)  # The original validator checks identities and UTC bounds.
    regional = json.loads((root / "data/volcano_events.json").read_bytes())
    reports = pd.DataFrame(notices["reports"])
    reports["time"] = pd.to_datetime(reports.time, utc=True, format="ISO8601")
    for field in ("alert", "color"):
        # Regional monitoring reports do not always publish a status level.
        reports[field] = reports[field].fillna("Not reported")
    # A regional bulletin may legitimately be associated with several volcanoes.
    reports["notice_id"] = (
        reports.volcano + "/" + reports.url.str.rsplit("/", n=1).str[-1]
    )
    reports["Published (UTC)"] = reports.time.dt.strftime("%d %b %Y · %H:%M")
    reports["Title"] = reports.title
    reports["Report type"] = reports["type"]
    reports["Summary"] = reports.summary
    reports["Scope"] = reports.scope.map(
        {"site": "This volcano", "regional": "Regional observatory update"}
    ).fillna(reports.scope)
    reports["Source URL"] = reports.url
    reports["Alert level"] = reports.alert.str.capitalize()
    reports["Aviation color"] = reports.color.str.capitalize()
    return Sample(
        tuple(notices["volcanoes"]),
        reports,
        observations(regional["fire"]),
        observations(regional["earthquake"]),
        notices["description"],
        max(pd.Timestamp(notices["start"]), pd.Timestamp(regional["start"])),
        min(pd.Timestamp(notices["end"]), pd.Timestamp(regional["end"])),
    )


def _readings(data, site, radius, start, end, kind):
    rows = nearby(data, site, radius).to_dataframe().reset_index(drop=True)
    rows["time"] = pd.to_datetime(rows.time, utc=True)
    rows = rows.loc[(rows.time >= start) & (rows.time < end)].copy()
    if kind == "thermal":
        rows["id"] = [
            f"thermal/{r.platform}/{r.time.isoformat()}/{r.lat}/{r.lon}"
            for r in rows.itertuples()
        ]
        rows["Reading"] = rows.value.map(lambda value: f"{value:g} MW")
        rows["Kind"] = "Thermal detection"
        rows["Summary"] = (
            "Satellite-observed heat can come from lava, wildfire or industrial sources. This detection alone does not identify an eruption."
        )
        rows["Depth (km)"] = None
    else:
        rows["id"] = "earthquake/" + rows.url.str.rsplit("/", n=1).str[-1]
        rows["Reading"] = rows.value.map(lambda value: f"M{value:g}")
        rows["Kind"] = "Earthquake"
        rows["Summary"] = (
            "Nearby seismic activity is not by itself evidence of an eruption. Magnitudes and depths may be revised."
        )
        rows["Depth (km)"] = rows.depth_km.round(1)
    rows["Title"] = rows.Kind + " · " + rows.Reading
    rows["Observed (UTC)"] = rows.time.dt.strftime("%d %b %Y · %H:%M:%S")
    rows["Distance (km)"] = rows.distance_km.round(2)
    rows["Location"] = rows.label
    rows["Latitude (°)"] = rows.lat
    rows["Longitude (°)"] = rows.lon
    rows["Source"] = data.attrs["agency"] + " · Offline sample"
    return rows.reset_index(drop=True)


def within(sample, site_id, radius, start, end):
    site = next((site for site in sample.sites if site["id"] == site_id), None)
    if site is None:
        raise ValueError(f"Unknown volcano: {site_id}")
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    if start >= end:
        raise ValueError("The end of a volcano interval must follow its start")
    reports = sample.reports
    reports = reports.loc[
        (reports.volcano == site_id) & (reports.time >= start) & (reports.time < end)
    ].copy()
    reports["lat"], reports["lon"] = site["lat"], site["lon"]
    first, last = max(sample.start, start), min(sample.end, end)
    return Region(
        site,
        radius,
        _readings(sample.thermal, site, radius, start, end, "thermal"),
        _readings(sample.earthquakes, site, radius, start, end, "earthquake"),
        reports.reset_index(drop=True),
        start,
        end,
        (first, last) if first < last else None,
    )


def overview(region):
    site = region.site
    return mo.Html(
        f"<h2>{escape(site['name'])}</h2><p>{escape(site['region'])} · "
        f"{escape(site['observatory'])} · Summit {site['elevation_m']:,} m</p>"
        f"<p>Within {region.radius} km: <strong>{len(region.thermal):,} thermal detections</strong> "
        f"and <strong>{len(region.earthquakes):,} earthquakes</strong>.</p>"
        f"<p><strong>{len(region.reports):,} notices</strong> published in this interval. "
        "A notice count is not an eruption count.</p>"
    )


def bulletin(reports):
    if reports.empty:
        return mo.md(
            "No notices were published for this volcano in the selected interval. This does not establish that the volcano was inactive."
        )
    items = "".join(
        '<article style="padding:20px 0;border-bottom:1px solid #ffffff18">'
        f"<p>{row.time:%d %b %Y %H:%M} UTC · {escape(row.type)}</p>"
        f'<h3><a href="{escape(row.url, quote=True)}" target="_blank" rel="noopener noreferrer">{escape(row.title)}</a></h3>'
        f"<p>{escape(row.summary)}</p><p>{escape(row.alert.capitalize())} · Aviation color {escape(row.color.capitalize())}"
        f" · {escape(row.scope)} scope</p></article>"
        for row in reports.sort_values("time", ascending=False).itertuples()
    )
    return mo.Html(f'<section aria-label="USGS volcano notices">{items}</section>')
