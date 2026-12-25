"""The original flare and solar-wind plots, supplied with the notebook's interval."""

import json

import constellation_insights as ci
from constellation_insights.science.solar import wind_model
from notebooks.phenomenologies.space_weather.data import ROOT, wind_sample


def view(shown, root=ROOT):
    """Count every in-range flare and bin each wind feed independently in UTC.

    Disk location filters and X-ray selection do not change the flare catalog totals.
    Wind gaps remain null; an absent instrument reading is never interpolated.
    """
    if getattr(shown, "coverage", None) is None:
        bounds, measurements = wind_sample(root)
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
