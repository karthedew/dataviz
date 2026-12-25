"""Read volcano notices and the observations around each summit."""

import json
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
import xarray as xr

from constellation_data.storage.samples import observations, volcano_reports
from constellation_data.volcanology import nearby
from notebooks.shared import publication

ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class Sample:
    sites: tuple[dict, ...]
    reports: pd.DataFrame
    thermal: xr.Dataset
    earthquakes: xr.Dataset
    description: str
    windows: tuple[tuple[pd.Timestamp, pd.Timestamp], ...]
    origin: str


@dataclass(frozen=True)
class Region:
    site: dict
    radius: int
    thermal: pd.DataFrame
    earthquakes: pd.DataFrame
    reports: pd.DataFrame
    start: pd.Timestamp
    end: pd.Timestamp
    coverage: tuple[tuple[pd.Timestamp, pd.Timestamp], ...] | None
    origin: str

    @property
    def readings(self):
        return pd.concat([self.thermal, self.earthquakes], ignore_index=True)


def load(root=ROOT):
    if (atlas := publication.atlas()) is None:
        notices = json.loads((root / "data/volcanoes.json").read_bytes())
        volcano_reports(notices)
        regional = json.loads((root / "data/volcano_events.json").read_bytes())
        thermal = observations(regional["fire"])
        earthquakes = observations(regional["earthquake"])
        reports = pd.DataFrame(notices["reports"])
        origin = "Offline sample"
    else:
        announcements = atlas.volcano_reports()
        if announcements is None:
            return None
        notices = announcements.attrs
        reports = announcements.to_dataframe().reset_index(drop=True)
        thermal = atlas.volcano_observations("fire")
        earthquakes = atlas.volcano_observations("earthquake")
        origin = "Published observations"
    reports["time"] = pd.to_datetime(reports.time, utc=True, format="ISO8601")
    for field in ("alert", "color"):
        # Regional notices and older publications can omit status levels.
        if field not in reports:
            reports[field] = "Not reported"
        else:
            reports[field] = reports[field].replace("", None).fillna("Not reported")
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
    windows = ((pd.Timestamp(notices["start"]), pd.Timestamp(notices["end"])),)
    if "coverage" in notices:
        windows = tuple(
            (pd.Timestamp(a, unit="ms", tz="UTC"), pd.Timestamp(b, unit="ms", tz="UTC"))
            for a, b in notices["coverage"]
        )
    return Sample(
        tuple(notices["volcanoes"]),
        reports,
        thermal,
        earthquakes,
        notices["description"],
        windows,
        origin,
    )


def _readings(data, site, radius, start, end, kind, origin):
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
    rows["Source"] = data.attrs["agency"] + " · " + origin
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
    coverage = tuple(
        (max(a, start), min(b, end)) for a, b in sample.windows if a < end and b > start
    )
    return Region(
        site,
        radius,
        _readings(sample.thermal, site, radius, start, end, "thermal", sample.origin),
        _readings(
            sample.earthquakes, site, radius, start, end, "earthquake", sample.origin
        ),
        reports.reset_index(drop=True),
        start,
        end,
        coverage or None,
        sample.origin,
    )
