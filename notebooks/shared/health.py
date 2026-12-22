"""Readings and positions for the State of Health notebooks, from the project's files.

Nothing here can open the lakehouse. A missing file means there are no readings, which
the notebooks show as such.
"""

import json
import tomllib
from datetime import UTC, datetime, timedelta
from html import escape
from pathlib import Path

import marimo as mo
import pandas as pd

import constellation_insights as ci
from constellation_insights.config.time_range import Calendar

ROOT = Path(__file__).resolve().parents[2]
READINGS = ["time", "instrument", "metric", "unit", "value", "text"]
TRACK = ["time", "lon", "lat", "altitude_km"]


def interval(state, root=ROOT) -> tuple[datetime, datetime]:
    """The UTC range that ``ci.state()`` stands for. The end is exclusive."""
    text = (root / "constellation-insights.toml").read_text(encoding="utf-8")
    window = tomllib.loads(text)["app"]["state"]["window"]
    calendar = Calendar.create(window["start"], window["end"], window["options"])
    return calendar.interval(state)


def _within(rows, start, end):
    rows = rows[(rows["time"] >= start) & (rows["time"] < end)]
    return rows.sort_values("time", kind="stable", ignore_index=True)


def readings(root, satellite_id, start, end) -> pd.DataFrame:
    """Recorded housekeeping and calibration readings, oldest first."""
    file = root / "data/operations.json"
    records = []
    if file.is_file():
        document = json.loads(file.read_bytes())
        records = [r for r in document["records"] if r["body"] == satellite_id]
    # A reading about the whole satellite names no instrument.
    rows = pd.DataFrame(records).reindex(columns=READINGS)
    rows["time"] = pd.to_datetime(rows["time"], utc=True, format="ISO8601")
    rows["instrument"] = rows["instrument"].fillna("")
    return _within(rows, start, end)


def track(root, satellite_id, start, end) -> pd.DataFrame:
    """Positions modelled from orbital elements with SGP4. They are not telemetry."""
    file = root / "data/orbits.json"
    positions, times = [], []
    if file.is_file():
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
