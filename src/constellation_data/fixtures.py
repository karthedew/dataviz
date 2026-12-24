"""Explicit offline samples. No repository initialization or network access."""

import json
import tomllib
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from constellation_insights.science.page import Selection


def sample(
    root: Path, address: str, window: timedelta | tuple[datetime, datetime]
) -> Selection:
    """Read [start, end) directly or anchor a relative window at the sample cutoff."""
    config = tomllib.loads((root / "data/preview.toml").read_text())
    if isinstance(window, timedelta):
        end = config["end"]
        start = end - window
    else:
        start, end = window
    if address not in config["samples"]:
        raise ValueError(f"No offline sample for {address}")
    entry = config["samples"][address]
    field = entry["field"]
    doc = json.loads((root / "data" / "samples" / entry["file"]).read_bytes())
    rows = pd.DataFrame(doc["records"]).rename(columns={"value": field})
    rows["time"] = pd.to_datetime(rows.time, utc=True)
    selected = rows.loc[(rows.time >= start) & (rows.time < end)]
    return Selection(selected, {field: doc["unit"]}, doc["description"], start, end)
