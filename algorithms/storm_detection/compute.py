"""Exploratory clustering of time-ordered flashes in continuous study windows."""

from datetime import UTC, datetime
from hashlib import sha256
from math import dist, pi, sin

import numpy as np
import xarray as xr

EARTH_KM = 6371.0


def _clusters(rows, xyz, times, radius_km, max_gap_seconds):
    """Join the nearest active seed, breaking exact ties by seed creation order.

    Keep the seed fixed to bound spatial chaining. An isolated flash can start
    a group but only groups reaching the count threshold enter the catalog.
    """
    # Great-circle distance is monotone in chord distance on the unit sphere.
    limit = 2 * sin(radius_km / (2 * EARTH_KM))
    # The observations already use microseconds. Compare Python integers in this
    # hot loop instead of allocating NumPy timedelta scalars for every active
    # seed at every flash. Keep NaT isolated, as a timedelta comparison does.
    ticks = times.astype("int64").tolist()
    missing = np.iinfo(np.int64).min
    gap = max_gap_seconds * 1_000_000
    groups, active = [], []
    for i in rows:
        now = ticks[i]
        active = (
            [g for g in active if ticks[g[-1]] != missing and now - ticks[g[-1]] <= gap]
            if now != missing
            else []
        )
        nearest = min(active, key=lambda g: dist(xyz[i], xyz[g[0]]), default=None)
        if nearest is None or dist(xyz[i], xyz[nearest[0]]) > limit:
            nearest = []
            groups.append(nearest)
            active.append(nearest)
        nearest.append(i)
    return groups


def _utc(text):
    timestamp = datetime.fromisoformat(text).astimezone(UTC)
    return np.datetime64(timestamp.replace(tzinfo=None), "us")


def _iso(time):
    return time.astype("datetime64[us]").item().isoformat() + "Z"


def _entry(case, rank, members, vectors, times, positions):
    first, last = times[members[0]], times[members[-1]]
    minutes = times[members].astype("datetime64[m]")
    _, counts = np.unique(minutes, return_counts=True)
    # Include the entire final minute, but never imply coverage outside the case.
    start = max(_utc(case["start"]), minutes[0])
    end = min(_utc(case["end"]), minutes[-1] + np.timedelta64(1, "m"))
    x, y, z = vectors[members].mean(axis=0)
    lat = np.degrees(np.arctan2(z, np.hypot(x, y)))
    lon = np.degrees(np.arctan2(y, x))
    # ID follows the seed even if another cluster overtakes it in the ranking.
    seed = f"{first}/{positions[members[0]].tolist()}"
    suffix = sha256(seed.encode()).hexdigest()[:16]
    return {
        "id": f"{case['id']}-{suffix}",
        "title": f"{case['title'].split(',')[0]} · Cluster {rank}",
        "source_region": case["id"],
        "center": [float(lat), float(lon)],
        "start": _iso(start),
        "end": _iso(end),
        "first_flash": _iso(first),
        "last_flash": _iso(last),
        "flash_count": len(members),
        "peak_per_minute": int(counts.max()),
    }


def compute(inputs: dict[str, xr.Dataset], parameters: dict) -> xr.Dataset:
    """Retain every qualifying flash once, plus its index in the source snapshot."""
    radius = parameters["radius_km"]
    gap = parameters["max_gap_seconds"]
    minimum = parameters["min_flashes"]
    if type(radius) not in (float, int) or not 0 < radius < pi * EARTH_KM / 2:
        raise ValueError("radius_km must be positive and below a quarter circumference")
    for key, value in (("max_gap_seconds", gap), ("min_flashes", minimum)):
        if type(value) is not int or value < 1:
            raise ValueError(f"{key} must be a positive integer")

    flashes = inputs["flashes"]
    times = flashes.time.values.astype("datetime64[us]")
    order = np.argsort(times, kind="stable")
    regions = flashes.storm.values
    positions = np.column_stack((flashes.lat.values, flashes.lon.values))
    lat, lon = np.radians(positions).T
    vectors = np.column_stack(
        (np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat))
    )
    xyz = vectors.tolist()
    catalog = []
    ids = np.full(len(times), "", dtype="T")
    for case in flashes.attrs["storms"]:
        rows = order[regions[order] == case["id"]]
        groups = _clusters(rows, xyz, times, radius, gap)
        retained = [g for g in groups if len(g) >= minimum]
        for rank, group in enumerate(sorted(retained, key=len, reverse=True), 1):
            entry = _entry(case, rank, group, vectors, times, positions)
            catalog.append(entry)
            ids[group] = entry["id"]

    keep = order[ids[order] != ""]
    result = (
        flashes.isel(obs=keep)
        .drop_encoding()
        .assign_coords(
            source_obs=("obs", keep),
            source_region=("obs", regions[keep]),
            storm=("obs", ids[keep]),
        )
    )
    return result.assign_attrs(
        title="GLM flash clusters",
        description=(
            f"Each flash joins the nearest active seed within {radius} km in its "
            f"study region. Groups expire after a gap over {gap} seconds. "
            f"Only groups of at least {minimum} flashes appear. "
            "These fixed windows can split moving storms or combine nearby cells."
        ),
        storms=catalog,
        source_flash_count=len(times),
    )
