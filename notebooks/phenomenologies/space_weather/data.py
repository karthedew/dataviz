"""Read flares, sunspot groups, X-ray flux and solar wind."""

import hashlib
import json
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path

import pandas as pd

from constellation_data.storage.samples import observations
from constellation_insights.science import solar as solar_models
from notebooks.shared import publication

ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class Sample:
    flares: pd.DataFrame  # the event catalog, newest first
    regions: pd.DataFrame  # daily sunspot reports
    flux: pd.DataFrame  # GOES XRS 0.1-0.8 nm, time and value in µW/m²
    instrument: str  # the satellite and instrument that measured the flux
    revision: str  # changes whenever the flare catalog changes
    forecast: dict  # issue-dated NOAA forecast
    kp: dict | None  # measured Kp and both published forecast products
    start: datetime
    end: datetime
    coverage: list | None = None
    wind: dict | None = None


def _times(rows, *columns):
    for column in columns:
        rows[column] = pd.to_datetime(rows[column], utc=True, format="ISO8601")
    return rows


def load(root=ROOT) -> Sample:
    """A publication can hold XRS flux even when no flare catalog is available."""
    if (atlas := publication.atlas()) is not None:
        return _published(atlas)
    raw = (root / "data/solar_events.json").read_bytes()
    document = json.loads(raw)
    # Use the same validated products as the original dashboard. Only the seven
    # daily cards combine the short forecast and outlook; the timeline keeps the
    # measured intervals, short forecast intervals and full outlook separate.
    document["geomagnetic"] = json.loads((root / "data/kp.json").read_bytes())
    kp_tables = {
        group.split("/")[1]: solar_models.dataset(group, json.loads(payload))
        for group, payload in solar_models.payloads(document).items()
        if group.startswith("solar/kp")
    }
    flares = _times(pd.DataFrame(document["events"]), "start", "peak", "end")
    flares = flares.sort_values("peak", ascending=False, ignore_index=True)
    regions = _times(pd.DataFrame(document["regions"]), "time")
    xrs = json.loads((root / "data/samples/space_weather.json").read_bytes())
    records = pd.DataFrame(xrs["records"])
    flux = _times(records[["time", "value"]], "time")
    instrument = ", ".join(sorted(records["label"].unique()))
    revision = hashlib.sha256(raw).hexdigest()[:12]
    return Sample(
        flares,
        regions,
        flux,
        instrument,
        revision,
        document.get("forecast", {}),
        solar_models.kp_model(kp_tables),
        pd.Timestamp(document["start"]).to_pydatetime(),
        pd.Timestamp(document["end"]).to_pydatetime(),
    )


def _published(atlas):
    data = atlas.solar() or {}
    catalog = solar_models.disk_model(data) if data else {}
    if data:
        flares = data["flares"].to_dataframe().reset_index(drop=True).replace("", None)
        regions = (
            data["regions"].to_dataframe().reset_index(drop=True).replace("", None)
        )
        start, end = (pd.Timestamp(catalog[k]) for k in ("start", "end"))
        coverage = catalog.get(
            "coverage", [[int(start.timestamp() * 1000), int(end.timestamp() * 1000)]]
        )
    else:
        # There is still a replay clock and a flux trace. Preserve an empty
        # schema for the linked catalog and mark coverage unknown throughout.
        flares = pd.DataFrame(
            columns=[
                "id",
                "start",
                "peak",
                "end",
                "class",
                "observatory",
                "region",
                "region_time",
                "position_source",
                "location",
                "lat",
                "lon",
            ]
        )
        regions = pd.DataFrame(columns=["id", "time"])
        end = pd.Timestamp(atlas.publication["end"])
        start, coverage = end - timedelta(days=7), []
    _times(flares, "start", "peak", "end", "region_time")
    _times(regions, "time")
    xrs = atlas.study("space_weather").to_dataframe().reset_index(drop=True)
    return Sample(
        flares.sort_values("peak", ascending=False, ignore_index=True),
        regions,
        _times(xrs[["time", "value"]].copy(), "time"),
        ", ".join(sorted(xrs.label.unique())) or "GOES XRS",
        atlas.snapshot,
        catalog.get("forecast", {}),
        solar_models.kp_model(data) if "kp" in data else None,
        start.to_pydatetime(),
        end.to_pydatetime(),
        coverage,
        atlas.solar_wind(),
    )


def within(sample, start, end) -> Sample:
    """Flares that peak in the range, and the flux measured in it.

    Sunspot reports stay whole, because a flare can name the report of the next day.
    """
    peak, time = sample.flares["peak"], sample.flux["time"]
    kp, bulletin = sample.kp, sample.forecast
    # A weekly publication holds its latest bulletins only. Earlier cutoffs
    # can show completed Kp intervals, but cannot recreate the forecast then.
    if sample.coverage is not None and end < sample.end:
        bulletin = {}
        if kp is not None:
            kp = {
                "start": start.isoformat(),
                "end": end.isoformat(),
                "observed": [
                    row
                    for row in kp["observed"]
                    if start <= pd.Timestamp(row["time"]) <= end - timedelta(hours=3)
                ],
                "days": [],
            }
    return replace(
        sample,
        flares=sample.flares[(peak >= start) & (peak < end)].reset_index(drop=True),
        flux=sample.flux[(time >= start) & (time < end)].reset_index(drop=True),
        forecast=bulletin,
        kp=kp,
        start=start,
        end=end,
    )


@cache
def wind_sample(root):
    """Read bundled measurements without opening a lakehouse or a network feed."""
    catalog = json.loads((root / "data/solar_events.json").read_bytes())
    coverage = [
        int(pd.Timestamp(catalog[name]).timestamp() * 1000) for name in ("start", "end")
    ]
    wind = {
        name: observations(
            json.loads((root / "data/samples" / f"{name}.json").read_bytes())
        )
        for name in ("solar_wind", "imf_bz")
    }
    return coverage, wind
