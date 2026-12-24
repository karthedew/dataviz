"""USGS observations with stable event identities and readable facts."""

import json
from dataclasses import dataclass, replace
from html import escape
from pathlib import Path

import marimo as mo
import pandas as pd

import constellation_insights as ci
from constellation_insights.science.stories import weekly_story
from constellation_insights.storage.samples import observations
from notebooks.shared import publication

ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class Sample:
    rows: pd.DataFrame
    description: str
    source_url: str
    source: str


def load(root=ROOT):
    atlas = publication.atlas()
    if atlas is None:
        document = json.loads((root / "data/samples/earthquake.json").read_bytes())
        data = observations(document)
        source = "USGS · Offline sample"
    else:
        data = atlas.study("earthquake")
        source = "USGS · Published catalog"
    rows = data.to_dataframe().reset_index(drop=True)
    rows["time"] = pd.to_datetime(rows.time, utc=True)
    # A revised magnitude or location still belongs to the provider's event.
    rows["id"] = rows.url.str.rsplit("/", n=1).str[-1]
    if rows.id.duplicated().any() or (rows.id == "").any():
        raise ValueError("Earthquake observations need unique USGS event IDs")
    rows["Event"] = [f"M{row.value:g} · {row.label}" for row in rows.itertuples()]
    rows["Location"] = rows.label
    rows["Magnitude"] = rows.value
    rows["Depth (km)"] = rows.depth_km.round(1)
    rows["Occurred (UTC)"] = rows.time.dt.strftime("%d %b %Y · %H:%M:%S")
    rows["USGS event"] = rows.id
    rows["Latitude (°)"] = rows.lat
    rows["Longitude (°)"] = rows.lon
    rows["Source URL"] = rows.url
    rows["Summary"] = (
        "Reported depth uses the contributing network’s reference datum; negative values can occur. Magnitudes and depths may be revised."
    )
    return Sample(rows, data.attrs["description"], data.attrs["source_url"], source)


def within(sample, start, end, *, strong=False):
    rows = sample.rows
    mask = (rows.time >= start) & (rows.time < end)
    if strong:
        mask &= rows.value >= 5
    return replace(sample, rows=rows.loc[mask].reset_index(drop=True))


def daily(rows, start, end):
    """Count complete-feed events; empty bins are zero, not inferred measurements."""
    bins = pd.date_range(start.floor("D"), end.ceil("D"), freq="D", inclusive="left")
    counts = rows.groupby(rows.time.dt.floor("D")).size().reindex(bins, fill_value=0)
    return pd.DataFrame({"time": bins, "value": counts.to_numpy()})


def overview(rows):
    if rows.empty:
        return mo.md("No earthquakes match this time range and magnitude filter.")
    largest = rows.loc[rows.value.idxmax()]
    return mo.md(
        f"### {len(rows):,} earthquakes\n\n"
        f"Largest magnitude **M{largest.value:g}**. "
        f"**{(rows.value >= 5).sum():,}** reached magnitude 5 or higher. "
        f"Depths range from **{rows.depth_km.min():.1f} to {rows.depth_km.max():.1f} km**."
    )


def story(rows):
    """Keep the original three science chapters, rendered as notebook outputs."""
    if rows.empty:
        return [mo.md("No earthquakes match this time range and magnitude filter.")]
    records = rows[["time", "value", "depth_km", "lat", "lon", "label"]].to_dict(
        "records"
    )
    for record in records:
        record["time"] = int(record["time"].timestamp() * 1000)
    chapters = weekly_story("earthquake", records)["chapters"]
    return [
        ci.ui.bars(
            [bar["label"] for bar in chapter["bins"]],
            [bar["value"] for bar in chapter["bins"]],
            title=chapter["title"],
            unit=chapter["metric"],
            note=chapter["text"],
            colors=["#61dfb6"],
        )
        for chapter in chapters
    ]


def bulletin(rows):
    """A readable source-linked list, using the same filtered records as the map."""
    if rows.empty:
        return mo.md("No earthquakes match this time range and magnitude filter.")
    items = "".join(
        '<article style="padding:18px 0;border-bottom:1px solid #ffffff18">'
        f'<h3><a href="{escape(row.url, quote=True)}" target="_blank" rel="noopener noreferrer">'
        f"M{row.value:g} · {escape(row.label)}</a></h3>"
        f"<p>{row.time:%d %b %Y %H:%M:%S} UTC · Depth {row.depth_km:.1f} km</p></article>"
        for row in rows.sort_values("time", ascending=False).itertuples()
    )
    return mo.Html(f'<section aria-label="USGS earthquake bulletin">{items}</section>')
