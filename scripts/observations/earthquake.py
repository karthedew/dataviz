"""USGS GeoJSON for both the weekly sample and the regional volcano searches."""

import json
from datetime import UTC, datetime, timedelta

from common import fetch, record, sample

QUAKES = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/2.5_week.geojson"


def events(payload, start, end):
    """Return original event IDs and reported origins for a bounded UTC window."""
    for feature in json.loads(payload)["features"]:
        props = feature["properties"]
        if props["type"] != "earthquake" or props["mag"] is None:
            continue
        time = datetime.fromtimestamp(props["time"] / 1000, UTC)
        if start < time <= end:
            lon, lat, depth = feature["geometry"]["coordinates"]
            place = props["place"] or feature["id"]
            row = record(time, props["mag"], place, lat, lon)
            row.update(depth_km=depth, url=props["url"])
            yield feature["id"], row


def earthquake(end):
    weekly = events(fetch(QUAKES), end - timedelta(days=7), end)
    return sample(
        "Earthquakes",
        "USGS",
        QUAKES,
        "Global earthquake epicenters of magnitude 2.5 or higher from the past week. "
        "Reported magnitudes can use different scales and may be revised.",
        "Magnitude",
        "M",
        (row for _, row in weekly if row["value"] >= 2.5),
    )
