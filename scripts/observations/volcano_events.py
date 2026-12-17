"""Collect regional earthquake and thermal observations for the volcano catalog."""

import argparse
import csv
import io
import json
from datetime import datetime, timedelta
from math import cos, radians, sin
from pathlib import Path
from urllib.parse import urlencode

from common import fetch, record, sample
from earthquake import events
from fire import FIRMS

DATA = Path(__file__).resolve().parents[2] / "data"
FDSN = "https://earthquake.usgs.gov/fdsnws/event/1/"
RADIUS_KM = 50
ANGLE = RADIUS_KM / 6371


def nearby(lat, lon, centers):
    """Compare epicentral distances using the haversine on a 6,371 km sphere."""
    for center in centers:
        dlat = radians(lat - center["lat"])
        if abs(dlat) > ANGLE:
            continue
        dlon = radians(lon - center["lon"])
        a = (
            sin(dlat / 2) ** 2
            + cos(radians(lat)) * cos(radians(center["lat"])) * sin(dlon / 2) ** 2
        )
        if a <= sin(ANGLE / 2) ** 2:
            return True
    return False


def thermal(centers, start, end, payload):
    rows = {}
    first, last = end, start
    data = io.TextIOWrapper(io.BytesIO(payload), encoding="utf-8-sig", newline="")
    for row in csv.DictReader(data):
        if row["satellite"] != "N20":
            continue
        time = datetime.fromisoformat(f"{row['acq_date']}T{row['acq_time'].zfill(4)}Z")
        first, last = min(first, time), max(last, time)
        if not start < time <= end or row["confidence"] not in {"nominal", "high"}:
            continue
        power = float(row["frp"] or 0)
        lat, lon = float(row["latitude"]), float(row["longitude"])
        if power > 0 and nearby(lat, lon, centers):
            label = f"NOAA-20 VIIRS · {row['confidence']} confidence"
            rows[time, lat, lon] = record(
                time, power, label, lat, lon, platform="NOAA-20"
            )

    # Guard against replacing a saved week with a sliver of a later rolling feed.
    if first > start + timedelta(hours=6) or last < end - timedelta(hours=6):
        raise ValueError(
            "FIRMS dates do not span the catalog week. Supply a matching --firms-csv."
        )
    return sample(
        "Regional thermal anomalies",
        "NASA FIRMS",
        FIRMS,
        f"NOAA-20 VIIRS pixels within {RADIUS_KM} km of a catalog volcano. "
        "Includes nominal and high-confidence detections with positive power. "
        "Heat sources can include wildfires and industrial activity.",
        "Fire radiative power",
        "MW",
        rows.values(),
    )


def earthquakes(centers, start, end):
    rows = {}
    for center in centers:
        params = {
            "format": "geojson",
            "eventtype": "earthquake",
            "starttime": start.isoformat().replace("+00:00", "Z"),
            "endtime": end.isoformat().replace("+00:00", "Z"),
            "latitude": center["lat"],
            "longitude": center["lon"],
            "maxradiuskm": RADIUS_KM,
        }
        payload = fetch(FDSN + "query?" + urlencode(params))
        if not payload:  # FDSN may return HTTP 204 for an empty result.
            continue
        for event_id, row in events(payload, start, end):
            if nearby(row["lat"], row["lon"], centers):
                # One event may be returned by several overlapping searches.
                rows[event_id] = row
    return sample(
        "Regional earthquakes",
        "USGS",
        FDSN,
        f"Earthquake epicenters within {RADIUS_KM} km of a catalog volcano, "
        "with no minimum magnitude. Proximity alone does not establish a volcanic cause.",
        "Magnitude",
        "M",
        rows.values(),
    )


def build(catalog, firms_csv):
    start, end = (datetime.fromisoformat(catalog[key]) for key in ("start", "end"))
    centers = catalog["volcanoes"]
    return {
        "start": catalog["start"],
        "end": catalog["end"],
        "fire": thermal(centers, start, end, firms_csv),
        "earthquake": earthquakes(centers, start, end),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=DATA / "volcanoes.json")
    parser.add_argument(
        "--firms-csv", type=Path, help="Reuse a saved global NOAA-20 FIRMS CSV"
    )
    parser.add_argument("--output", type=Path, default=DATA / "volcano_events.json")
    args = parser.parse_args()
    catalog = json.loads(args.catalog.read_bytes())
    payload = args.firms_csv.read_bytes() if args.firms_csv else fetch(FIRMS)
    events = build(catalog, payload)
    text = json.dumps(events, ensure_ascii=False, allow_nan=False, indent=2)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temp = args.output.with_suffix(".json.tmp")
    temp.write_text(text + "\n", encoding="utf-8")
    temp.replace(args.output)
    for name in ("fire", "earthquake"):
        print(f"{name}: {len(events[name]['records'])} rows")


if __name__ == "__main__":
    main()
