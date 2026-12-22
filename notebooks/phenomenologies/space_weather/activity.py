"""The original flare and solar-wind plots, supplied with the notebook's interval."""

import json
from functools import cache

import pandas as pd

import constellation_insights as ci
from constellation_insights.science.solar import wind_model
from constellation_insights.storage.samples import observations

from .solar import ROOT


@cache
def _sources(root):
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


def view(shown, root=ROOT):
    """Count every in-range flare and bin each wind feed independently in UTC.

    Disk location filters and X-ray selection do not change the flare catalog totals.
    Wind gaps remain null; an absent instrument reading is never interpolated.
    """
    if getattr(shown, "coverage", None) is None:
        bounds, measurements = _sources(root)
        coverage = [bounds]
    else:
        coverage, measurements = shown.coverage, shown.wind
    events = {
        "start": shown.start.isoformat(),
        "end": shown.end.isoformat(),
        "events": json.loads(
            shown.flares[["id", "peak", "class"]].to_json(
                orient="records", date_format="iso"
            )
        ),
        "coverage": coverage,
    }
    period = {
        "start": int(shown.start.timestamp() * 1000),
        "end": int(shown.end.timestamp() * 1000),
    }
    wind = wind_model(measurements, shown.end.isoformat(), period=period)
    return ci.ui.solar_activity(events, wind)
