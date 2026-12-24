"""State of health and instrument calibration for one week, made from the lake.

State of health is how a body works: temperatures, currents, modes, orbit, and how
late its data arrives. Calibration is how an instrument is tuned. A calibration
reading always names its `register`, the field that holds it. That is how the page
tells the two apart under an instrument.

Readings with a temperature, current, mode or flag come from the satellite, inside the
public GOES-R files. The other names say what was worked out on the ground: "Delivery
delay", "Catalog delay", "Processing delay", "Time since", "from orbital elements",
"NOAA". The thruster
minutes are counted here from a flag in the magnetometer feed.
"""

import re
from collections.abc import Iterator, Mapping
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from ..storage.lake import Lake
from .weekly_common import load, naive

DAY = timedelta(days=1)
HOUR = timedelta(hours=1)
# A satellite that is silent for longer has no reading at all.
MONTH = timedelta(days=30)
SOURCE = "https://registry.opendata.aws/noaa-goes/"
# One of several sensors that tell the same is enough for the page. The lake has all.
SPARE = {
    "XRS circuit board 2 temperature",
    "EUVS-B detector temperature",
    "EUVS-C detector 2 temperature",
    "SGPS-X telescope 2 temperature",
    "SGPS-X telescope 3 temperature",
    "SGPS+X telescope 2 temperature",
    "SGPS+X telescope 3 temperature",
    "XRS run control mode",
    "GSICS harmonization slope, band 13",
}
UNITS = {"degrees_C": "°C"}
# NOAA's status page names the magnetometer differently.
CODES = {"GMAG": "MAG"}


def operations(
    lake: Lake,
    start: datetime,
    end: datetime,
    registry: Mapping[str, dict],
    station_ids: list[str],
) -> dict | None:
    """The operations.json document, or None when no feed has a reading.

    `registry` and `station_ids` must name only bodies of the same batch, because the
    store refuses a reading of any other.
    """
    start, end = naive(start), naive(end)
    bodies = {
        name: (id, set(sat["instruments"]))
        for id, sat in registry.items()
        for name in (sat["name"], *sat["aliases"])
    }
    records = []
    for feed in (_operator, _orbits, _on_board, _thrusters, _deliveries, _catalogs):
        for platform, code, time, reading in feed(lake, start, end):
            id, codes = bodies.get(platform, (None, ()))
            if id and (not code or code in codes):
                instrument = {"instrument": code} if code else {}
                records.append({"body": id, **instrument, "time": _iso(time)} | reading)
    records += _airports(lake, start, end, set(station_ids))
    return {"source_url": SOURCE, "records": records} if records else None


def _number(metric, value, unit, **more) -> dict:
    # A float32 such as 14.683266 gains false digits as a float64.
    return {"metric": metric, "value": float(f"{value:.7g}"), "unit": unit, **more}


def _read(lake, id, **options) -> pd.DataFrame:
    """Rows of a dataset, none when it was never collected."""
    rows = load(lake, id, **options)
    return pd.DataFrame() if rows is None else rows.to_dataframe()


# Measured on board


def _on_board(lake, start, end) -> Iterator[tuple]:
    rows = _read(lake, "noaa_goes_housekeeping/readings", start=start, end=end)
    if rows.empty:
        return
    hour = rows["time"].dt.floor("h")
    rows = rows[~rows["metric"].isin(SPARE)].assign(hour=hour)
    same = ["platform", "instrument", "metric", "hour"]
    newest = rows.drop_duplicates(same, keep="last")
    for row in newest.itertuples():
        register = {"register": row.register} if row.kind == "calibration" else {}
        if row.meaning:
            reading = {"metric": row.metric, "text": _capital(row.meaning), **register}
        else:
            unit = UNITS.get(row.unit, row.unit)
            reading = _number(row.metric, row.value, unit, **register)
        yield row.platform, row.instrument, row.time, reading


def _thrusters(lake, start, end) -> Iterator[tuple]:
    """GOES reports once a minute whether a thruster fires, so flags are minutes."""
    columns = ["platform", "arcjet_flag"]
    since = max(start, end - 2 * DAY)
    rows = _read(lake, "noaa_swpc/magnetometer", start=since, end=end, columns=columns)
    if rows.empty:
        return
    last = rows["time"].max()
    rows = rows[rows["time"] > last - DAY]
    for platform, flags in rows.groupby("platform")["arcjet_flag"]:
        minutes = _number("Thruster firing, last 24 h", flags.sum(), "min")
        yield platform, "", last, minutes


# Worked out on the ground


def _orbits(lake, start, end) -> Iterator[tuple]:
    rows = _read(lake, "celestrak_gp/elements", end=end)
    if rows.empty:
        return
    # An older set still holds when no new one came this week.
    newest = ~rows.duplicated("platform", keep="last")
    for row in rows[newest | (rows["time"] >= start)].itertuples():
        for name, height in (("Perigee", row.perigee), ("Apogee", row.apogee)):
            metric = f"{name} height, from orbital elements"
            yield row.platform, "", row.time, _number(metric, round(height, 1), "km")


def _deliveries(lake, start, end) -> Iterator[tuple]:
    """How late files reach the public archive, and whether an instrument fell silent."""
    columns = ["platform", "instrument", "received", "latency_s"]
    since = max(start, end - 2 * DAY)
    rows = _read(lake, "noaa_delivery/granules", start=since, end=end, columns=columns)
    rows = rows[rows["received"] <= end] if len(rows) else rows
    if rows.empty:
        return
    # GOES files arrive all the time. The newest of any satellite therefore shows how
    # far the collection got, and a pause in it does not look like a silent satellite.
    for (platform, code), files in rows.groupby(["platform", "instrument"]):
        yield from _delays(platform, code, files, rows, "received", "Delivery", "s")


def _catalogs(lake, start, end) -> Iterator[tuple]:
    """How long after the observation the USGS lists it, or NASA has processed it."""
    for id, arrival, name in (
        ("usgs_landsat/scenes", "created", "Catalog"),
        ("nasa_cmr/granules", "received", "Processing"),
    ):
        rows = _read(lake, id, start=end - MONTH, end=end)
        if rows.empty:
            continue
        rows = rows[rows[arrival] <= end]
        # A Landsat scene holds the bands of both instruments.
        rows = rows.assign(instrument=rows.get("instrument", ""))
        for (platform, code), files in rows.groupby(["platform", "instrument"]):
            yield from _delays(platform, code, files, rows, arrival, name, "h")


def _delays(platform, code, files, feed, arrival, name, unit) -> Iterator[tuple]:
    """The delays of one instrument, and how long it has been silent. The newest file
    in the whole `feed` shows how far the collection got."""
    last = feed[arrival].max()
    silent = round((last - files[arrival].max()) / HOUR, 2)
    yield platform, code, last, _number("Time since newest file", silent, "h")
    files = files.sort_values(arrival)
    files = files[files["latency_s"].notna()]
    recent = files[files[arrival] > last - DAY]
    scale = {"s": 1, "h": 3600}[unit]
    # Collection begins with the last few hours, which are no day yet.
    if len(recent) and feed[arrival].min() <= last - DAY + HOUR:
        median = round(recent["latency_s"].median() / scale, 1)
        yield platform, code, last, _number(f"{name} delay, median 24 h", median, unit)
    if len(files):
        newest = files.iloc[-1]
        delay = round(newest["latency_s"] / scale, 1)
        metric = f"{name} delay, newest file"
        yield platform, code, newest[arrival], _number(metric, delay, unit)


def _operator(lake, start, end) -> Iterator[tuple]:
    """What NOAA says about each satellite, at the date printed on its page."""
    rows = _read(lake, "noaa_ospo/status", end=end)
    if rows.empty:
        return
    for row in rows.drop_duplicates("platform", keep="last").itertuples():
        for metric, text in (
            ("NOAA operational status", row.status),
            ("NOAA subsystem status", _summary(_colors(row.subsystems))),
        ):
            if text:
                yield row.platform, "", row.time, {"metric": metric, "text": text}
        parts = {}
        for name, color in _colors(row.instruments):
            code, _, part = name.partition(" - ")
            parts.setdefault(CODES.get(code, code), []).append(f"{part} {color}")
        for code, words in parts.items():
            text = _capital(", ".join(words).strip())
            reading = {"metric": "NOAA instrument status", "text": text}
            yield row.platform, code, row.time, reading


def _colors(text) -> list[tuple[str, str]]:
    """Split "ABI green, OMPS - Limb not reported" into names and colors."""
    words = re.findall(r"([^,]+?) (green|yellow|orange|red|blue|not reported)\W*", text)
    return [(name.strip(), color) for name, color in words]


def _summary(parts) -> str:
    """Name what is not green and count the rest."""
    other = [f"{name} {color}" for name, color in parts if color != "green"]
    green = len(parts) - len(other)
    if not other:
        return f"All {green} green" if green else ""
    return ", ".join([*other, *([f"{green} others green"] if green else [])])


def _airports(lake, start, end, ids) -> list[dict]:
    """Hours without a report. The only operational fact a weather report has."""
    rows = _read(lake, "iem_metar/reports", start=start, end=end, columns=["station"])
    if rows.empty:
        return []
    # The newest report of any airport shows how far the collection got.
    last = rows["time"].max()
    records = []
    for station, time in rows.groupby("station")["time"].max().items():
        if station in ids:
            silent = round((last - time) / timedelta(hours=1), 2)
            reading = _number("Time since last report", silent, "h")
            records.append({"body": station, "time": _iso(last)} | reading)
    return records


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _iso(time) -> str:
    return pd.Timestamp(np.datetime64(time, "ms")).isoformat() + "Z"
