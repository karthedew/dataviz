"""Read State of Health measurements and modelled positions of one satellite."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd

from notebooks.shared import publication

ROOT = Path(__file__).resolve().parents[2]
READINGS = ["time", "instrument", "metric", "unit", "value", "text"]
TRACK = ["time", "lon", "lat", "altitude_km"]


def _within(rows, start, end):
    rows = rows[(rows["time"] >= start) & (rows["time"] < end)]
    return rows.sort_values("time", kind="stable", ignore_index=True)


def readings(root, satellite_id, start, end) -> pd.DataFrame:
    """Recorded housekeeping and calibration readings, oldest first."""
    file = root / "data/operations.json"
    records = []
    if (atlas := publication.atlas()) is not None:
        operations = atlas.operations()
        if operations is not None:
            records = operations.isel(
                obs=operations.body == satellite_id
            ).to_dataframe()
    elif file.is_file():
        document = json.loads(file.read_bytes())
        records = [r for r in document["records"] if r["body"] == satellite_id]
    # A reading about the whole satellite names no instrument.
    rows = pd.DataFrame(records).reindex(columns=READINGS)
    rows["time"] = pd.to_datetime(rows["time"], utc=True, format="ISO8601")
    rows["instrument"] = rows["instrument"].fillna("")
    rows["text"] = rows["text"].replace("", None)
    return _within(rows, start, end)


def track(root, satellite_id, start, end) -> pd.DataFrame:
    """Positions modelled from orbital elements with SGP4. They are not telemetry."""
    file = root / "data/orbits.json"
    positions, times = [], []
    if (atlas := publication.atlas()) is not None:
        orbits = atlas.read("orbits")
        if satellite_id in orbits.satellite.values:
            rows = orbits.sel(satellite=satellite_id).to_dataframe().reset_index()
            rows = rows.rename(columns={"alt": "altitude_km"})
            rows["time"] = pd.to_datetime(rows.time, utc=True)
            return _within(rows[TRACK], start, end)
    elif file.is_file():
        document = json.loads(file.read_bytes())
        first = datetime.fromisoformat(document["start"]).astimezone(UTC)
        step = timedelta(seconds=document["step_seconds"])
        for satellite in document["satellites"]:
            if satellite["id"] == satellite_id:
                positions = satellite["positions"]
        times = [first + n * step for n in range(len(positions))]
    rows = pd.DataFrame(positions, columns=TRACK[1:])
    rows.insert(0, "time", pd.to_datetime(pd.Series(times, dtype=object), utc=True))
    return _within(rows, start, end)
