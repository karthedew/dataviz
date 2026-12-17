# /// script
# requires-python = ">=3.14"
# dependencies = ["skyfield==1.55", "sgp4==2.27"]
# ///
"""Compute where a satellite was and will be from its public orbital elements."""

import json
from datetime import UTC, datetime, timedelta

import numpy as np
from skyfield.api import EarthSatellite, load, wgs84

BACK = timedelta(days=7)
# The pages need positions up to the current hour. CelesTrak may refuse or fail for a
# day or two, and an estimate from older elements is better than no globe.
AHEAD = timedelta(days=3)
# The error of SGP4 grows by kilometres per day away from the epoch.
TOO_OLD = timedelta(days=10)
MINUTE = np.timedelta64(1, "m")


def decode(path, meta):
    norad, text = meta["set"]["norad"], path.read_text(encoding="utf-8")
    if not text.startswith("["):
        raise ValueError(f"no elements for {norad}: {text[:100].strip()}")
    (row,) = json.loads(text)
    if str(row["NORAD_CAT_ID"]) != norad:
        raise ValueError(f"asked for {norad} and got {row['NORAD_CAT_ID']}")
    epoch = datetime.fromisoformat(row["EPOCH"]).replace(tzinfo=UTC)
    timescale = load.timescale(builtin=True)
    satellite = EarthSatellite.from_omm(timescale, row)
    model = satellite.model
    tables = {
        "elements": {
            "time": np.array([row["EPOCH"]], dtype="datetime64[us]"),
            "object_id": np.array([row["OBJECT_ID"]]),
            "mean_motion": np.array([float(row["MEAN_MOTION"])]),
            "inclination": np.array([float(row["INCLINATION"])]),
            "eccentricity": np.array([float(row["ECCENTRICITY"])]),
            "bstar": np.array([float(row["BSTAR"])]),
            "perigee": np.array([model.altp * model.radiusearthkm]),
            "apogee": np.array([model.alta * model.radiusearthkm]),
        }
    }
    now = meta["end"].replace(minute=0, second=0, microsecond=0)
    if now - epoch < TOO_OLD:
        start = _start(now, norad, meta["context"]["celestrak_gp/elements"])
        if positions := _positions(satellite, timescale, start, now):
            tables["ephemeris"] = positions
    return tables


def _start(now, norad, stored):
    """Leave positions alone that were computed from elements closer to their time."""
    week = now - BACK
    if not stored:
        return week
    epochs = stored["time"][stored["norad"] == norad]
    if not len(epochs):
        return week
    newest = epochs.max().astype("datetime64[m]").item().replace(tzinfo=UTC)
    # The last day is always renewed, because some of it was still predicted.
    return max(week, min(newest, now - timedelta(days=1)))


def _positions(satellite, timescale, start, now):
    """Positions for each minute, up to where the orbit reaches the ground, if it does."""
    minutes = np.arange((now + AHEAD - start) // timedelta(minutes=1) + 1)
    moments = timescale.utc(*start.timetuple()[:4], start.minute + minutes)
    track = satellite.at(moments)
    point = wgs84.geographic_position_of(track)
    time = np.datetime64(start.replace(tzinfo=None), "us") + minutes * MINUTE
    # Coarser rounding than 1 m turns the slow GOES ground track into a staircase.
    lon = np.round(point.longitude.degrees, 5)
    failed = np.array([message is not None for message in track.message])
    down = failed | ~(point.elevation.m > 0)
    count = int(np.argmax(down)) if down.any() else len(down)
    if not count:
        return None
    columns = {
        "time": time,
        "lat": np.round(point.latitude.degrees, 5),
        "lon": np.where(lon >= 180, lon - 360, lon),
        "elevation": np.round(point.elevation.m),
        "predicted": time > np.datetime64(now.replace(tzinfo=None), "us"),
    }
    return {name: values[:count] for name, values in columns.items()}
