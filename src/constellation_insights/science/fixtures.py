"""Explicit offline samples. No repository initialization or network access."""

import json
import tomllib
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd


@dataclass(frozen=True)
class Selection:
    rows: pd.DataFrame
    units: dict[str, str]
    description: str
    start: datetime
    end: datetime

    def frame(self):
        return self.rows.copy()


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
