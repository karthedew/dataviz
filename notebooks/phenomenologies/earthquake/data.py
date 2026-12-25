"""Read the USGS earthquakes, with stable event identities."""

import json
from dataclasses import dataclass, replace
from pathlib import Path

import pandas as pd

from constellation_data.storage.samples import observations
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
