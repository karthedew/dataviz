"""Sample the rolling NOAA-20 VIIRS fire feed from NASA FIRMS."""

import csv
import io
from datetime import datetime, timedelta

from common import fetch, record, sample

FIRMS = (
    "https://firms.modaps.eosdis.nasa.gov/data/active_fire/"
    "noaa-20-viirs-c2/csv/J1_VIIRS_C2_Global_7d.csv"
)


def fire(end, payload=None):
    start = end - timedelta(days=7)
    interval = timedelta(hours=6)
    cells = {}
    data = io.TextIOWrapper(
        io.BytesIO(fetch(FIRMS) if payload is None else payload),
        encoding="utf-8-sig",
        newline="",
    )
    for row in csv.DictReader(data):
        if row["confidence"] not in {"nominal", "high"} or not row["frp"]:
            continue
        time = datetime.fromisoformat(f"{row['acq_date']}T{row['acq_time'].zfill(4)}Z")
        power = float(row["frp"])
        if not (start < time <= end and power > 0):
            continue
        lat, lon = float(row["latitude"]), float(row["longitude"])
        # Align the 28 right-closed intervals to the replay cutoff.
        cell = (end - time) // interval, lat // 5, lon // 5
        if cell not in cells or power > cells[cell]["value"]:
            label = f"NOAA-20 VIIRS · {row['confidence']} confidence"
            cells[cell] = record(time, power, label, lat, lon, platform="NOAA-20")
    return sample(
        "Fire & Thermal Anomalies",
        "NASA FIRMS",
        FIRMS,
        "NOAA-20 VIIRS. Strongest nominal or high-confidence detection per 5° cell "
        "every six hours for the past week. Hotspots can include volcanoes and gas flares.",
        "Fire radiative power",
        "MW",
        cells.values(),
    )
