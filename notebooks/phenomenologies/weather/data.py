"""Read the airport temperature reports of the selected range."""

import json
from functools import lru_cache

import pandas as pd

from notebooks.shared import publication


@lru_cache(maxsize=4)
def _sample(path, modified, size):
    # File identity invalidates the cache when a refreshed sample replaces this one.
    document = json.loads(path.read_bytes())
    reports = _reports(pd.DataFrame(document.pop("records")))
    return document, reports


def _reports(rows):
    rows["time"] = pd.to_datetime(rows.time, utc=True, format="ISO8601")
    rows = rows.sort_values("time", kind="stable", ignore_index=True)
    rows["report_id"] = rows.label + "/" + rows.time.astype(str)
    if rows.report_id.duplicated().any():
        raise ValueError("Weather reports must have one record per station and time")
    return rows


def load(root, start, end):
    """Read only this subject; the calendar uses an exclusive end."""
    if (atlas := publication.selected(start, end)) is not None:
        temperatures = atlas.study("weather")
        return (
            dict(temperatures.attrs, snapshot=atlas.snapshot),
            _reports(temperatures.to_dataframe().reset_index(drop=True)),
        )
    path = root / "data/samples/weather.json"
    stat = path.stat()
    source, rows = _sample(path, stat.st_mtime_ns, stat.st_size)
    return source.copy(), rows.loc[(rows.time >= start) & (rows.time < end)].copy()
