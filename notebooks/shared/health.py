"""State of Health readings and modelled positions on the same publication."""

import json
from datetime import UTC, datetime, timedelta
from html import escape
from pathlib import Path

import marimo as mo
import pandas as pd

import constellation_insights as ci
from notebooks.shared import publication
from notebooks.shared.window import interval as interval  # noqa: PLC0414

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


def _title(label):
    return f'<div style="font-weight:600;font-size:13px">{escape(label)}</div>'


def _missing(label, reason):
    notice = f'<p style="color:#bdbdc6;margin:8px 0">{escape(reason)}</p>'
    return mo.Html(f"<div>{_title(label)}{notice}</div>")


def _table(label, names, rows):
    def line(tag, values):
        style = "text-align:left;padding:5px 12px 5px 0;border-bottom:1px solid #34343d"
        cells = (f'<{tag} style="{style}">{escape(str(v))}</{tag}>' for v in values)
        return f"<tr>{''.join(cells)}</tr>"

    head, body = line("th", names), "".join(line("td", row) for row in rows)
    table = f"<thead>{head}</thead><tbody>{body}</tbody>"
    style = "width:100%;margin-top:8px;font-size:13px;border-collapse:collapse"
    return mo.Html(f'<div>{_title(label)}<table style="{style}">{table}</table></div>')


def position(rows, column, *, label, unit):
    """A modelled coordinate over time."""
    if rows.empty:
        return _missing(label, "No modelled track in this time range")
    return ci.ui.time_series(
        rows, value=column, label=f"{label}, modelled (SGP4)", unit=unit
    )


def chart(rows, metric, *, instrument="", tolerance="1h"):
    """One measurement over time. Its line breaks where readings are over 2 h apart."""
    chosen = rows[(rows["instrument"] == instrument) & (rows["metric"] == metric)]
    chosen = chosen[chosen["value"].notna()]
    label = f"{instrument} · {metric}" if instrument else metric
    if chosen.empty:
        return _missing(label, "No reading in this time range")
    unit = str(chosen["unit"].iloc[-1])
    return ci.ui.time_series(chosen, label=label, unit=unit, tolerance=tolerance)


def words(rows, metric, *, instrument=""):
    """A mode or state, with the time of each change."""
    chosen = rows[(rows["instrument"] == instrument) & (rows["metric"] == metric)]
    chosen = chosen[chosen["text"].notna()]
    label = f"{instrument} · {metric}" if instrument else metric
    if chosen.empty:
        return _missing(label, "No reading in this time range")
    changes = chosen[chosen["text"] != chosen["text"].shift()]
    times = changes["time"].dt.strftime("%Y-%m-%d %H:%M")
    return _table(label, ["Since (UTC)", "State"], zip(times, changes["text"]))


def latest(rows):
    """The newest reading of every measurement."""
    if rows.empty:
        return _missing("Latest readings", "No reading in this time range")
    newest = rows.groupby(["instrument", "metric"], as_index=False).tail(1)
    newest = newest.sort_values(["instrument", "metric"])
    shown = zip(
        newest["instrument"],
        newest["metric"],
        newest["text"].astype(object).fillna(newest["value"]),
        newest["unit"],
        newest["time"].dt.strftime("%Y-%m-%d %H:%M"),
    )
    names = ["Instrument", "Measurement", "Value", "Unit", "Time (UTC)"]
    return _table("Latest readings", names, shown)
