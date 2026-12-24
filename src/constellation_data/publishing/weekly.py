"""Cut one complete week out of the lake, as the batch that `store.ingest` publishes.

Only the lake is read, never the network. The pages describe how their observations
were sampled, so the rules here are those of the collectors in scripts/observations.

A further feed for Analysis needs one entry in FEEDS and its "observations/<key>" in
the sources of a phenomenology.
"""

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isnan
from pathlib import Path

import numpy as np

from constellation_insights.config.catalog import OBSERVATIONS
from constellation_insights.config.registry import Registry

from ..storage.lake import Lake, NotCollected
from .weekly_checks import sift
from .weekly_common import (
    FIRES,
    GOOD,
    SILENCE,
    fault_note,
    faulty_pixels,
    is_real,
    load,
    spoken,
)

WEEK = timedelta(days=7)
ORBIT_STEP = np.timedelta64(180, "s")
HOUR = np.timedelta64(1, "h")
MINUTE = np.timedelta64(1, "m")
LATE = np.timedelta64(SILENCE)

log = logging.getLogger(__name__)


class NoData(LookupError):
    """The lake holds nothing for this part of the batch."""


def build(lake: Lake, end: datetime, folder: Path, registry: Registry) -> dict:
    """Write the batch for the seven days before `end`, a whole UTC hour.

    Returns the parts that could not be made and why. Each one fails alone. Whether the
    rest is enough for a publication is for `jobs.validate_window` to say.
    """
    # Imported late, so that a test can replace either module.
    from . import weekly_events, weekly_health

    start = end - WEEK
    missing, bodies, accepted = {}, _bodies(registry), {}

    def write(name, make, *args):
        try:
            doc = make(lake, start, end, *args)
            if doc is None:
                raise NoData("nothing was collected")
            doc, refused = sift(name, doc, accepted, registry.ground)
            for field, why in refused.items():
                log.warning("%s, %s: %s", name, field, why)
                missing[f"{name}/{field}"] = why
            if not all(doc.get(field, True) for field in ("records", "satellites")):
                raise NoData("none of its rows could be used")
            text = json.dumps(doc, ensure_ascii=False, allow_nan=False)
        except (NoData, NotCollected) as exc:
            log.warning("%s is left out: %s", name, exc)
            missing[name] = str(exc)
            return {}
        except Exception as exc:
            log.exception("%s is left out", name)
            missing[name] = f"{type(exc).__name__}: {exc}"
            return {}
        path = folder / f"{name}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        accepted[name] = doc
        return doc

    tracks = write("orbits", orbits, registry)
    shown = {sat["id"] for sat in tracks.get("satellites", [])}
    if shown:
        for id in registry.keys() - shown:
            missing[f"orbits/{registry[id]['name']}"] = (
                "its positions or elements are incomplete"
            )
    sites = write("stations", stations)
    ground = {site["id"] for site in sites.get("stations", [])}
    for key in OBSERVATIONS:
        if key in RULES:
            doc = write(f"samples/{key}", RULES[key], bodies)
        else:
            doc = write(f"samples/{key}", supplemental, bodies, key)
        if key == "weather":
            ground |= {row["body"] for row in doc.get("records", [])}

    write("solar_events", weekly_events.solar_events)
    write("storms", weekly_events.storms)
    if catalog := write("volcanoes", weekly_events.volcanoes):
        write("volcano_events", weekly_events.volcano_events, catalog)
    # A publication refuses readings of a body that it does not hold.
    fleet = {id: registry[id] for id in registry if id in shown}
    write("operations", weekly_health.operations, fleet, ground)
    return missing


# Bodies


def _bodies(registry: Registry) -> dict[str, str]:
    """The NORAD number behind each name a dataset may use."""
    return {
        name: id
        for id, sat in registry.items()
        for name in (sat["name"], *sat["aliases"])
    }


def orbits(lake: Lake, start: datetime, end: datetime, registry: Registry) -> dict:
    """Every third stored minute, for satellites whose week is complete."""
    columns = ["platform", "lat", "lon", "elevation"]
    rows = _read(lake, "celestrak_gp/ephemeris", start, end, columns, closed="both")
    if rows is None:
        raise NoData("no satellite positions were collected")
    first = _moment(start)
    count = (_moment(end) - first) // ORBIT_STEP + 1
    since = rows["time"] - first
    rows = _keep(rows, since % ORBIT_STEP == np.timedelta64(0, "s"))
    satellites = []
    for id, entry in registry.items():
        track = _keep(rows, rows["platform"] == entry["name"])
        found = len(np.unique(track["time"]))
        elements = _elements(lake, id, entry["name"], end)
        if found < count or not elements:
            log.warning(
                "%s is left out, with %d of %d positions and %s orbital elements",
                *(entry["name"], found, count, "its" if elements else "no"),
            )
            continue
        # Coarser rounding turns the slow ground track of GOES into a staircase.
        places = zip(
            np.round(track["lon"], 5).tolist(),
            np.round(track["lat"], 5).tolist(),
            np.round(track["elevation"] / 1000, 3).tolist(),
        )
        satellites.append(
            {**entry, **elements, "positions": [list(place) for place in places]}
        )
    if not satellites:
        info = lake.info("celestrak_gp/ephemeris")
        raise NoData(
            f"no satellite has positions for the whole week that ends on {spoken(end)}. "
            f"The stored positions reach from {spoken(info.first)} to {spoken(info.last)}"
        )
    return {
        "start": _iso(start),
        "step_seconds": int(ORBIT_STEP.astype(int)),
        "source_url": "https://celestrak.org/NORAD/elements/",
        "description": "SGP4 estimates from CelesTrak orbital elements, sampled every "
        "three minutes. Positions are modeled and can drift from measured tracks.",
        "satellites": satellites,
    }


def _elements(lake, id, name, end) -> dict | None:
    """The newest set at the end of the week, or the first one after it."""
    info = lake.info("celestrak_gp/elements")
    if info is None:
        return None
    # Older lakes were filled before these two columns were kept.
    optional = {"INCLINATION": "inclination", "OBJECT_ID": "object_id"}
    stored = json.loads(info.attrs["variables"])
    optional = {key: column for key, column in optional.items() if column in stored}
    columns = ["mean_motion", *optional.values()]
    sets = lake.read(info.id, where=[("platform", "==", name)], columns=columns)
    if not sets.sizes["obs"]:
        return None
    at = np.searchsorted(sets["time"].values, _moment(end), side="right") - 1
    chosen = {column: var.values[max(at, 0)] for column, var in sets.variables.items()}
    epoch = str(chosen["time"])
    more = {key: _plain(chosen[column]) for key, column in optional.items()}
    return {
        "source_url": "https://celestrak.org/NORAD/elements/gp.php"
        f"?CATNR={id}&FORMAT=json",
        "epoch": f"{epoch}Z",
        "elements": {
            "NORAD_CAT_ID": int(id),
            "EPOCH": epoch,
            "MEAN_MOTION": float(chosen["mean_motion"]),
            **{k: v for k, v in more.items() if v not in ("", None)},
        },
    }


def stations(lake: Lake, start: datetime, end: datetime) -> dict:
    """The IU sites open at the end of the week. Rows are dated by their opening."""
    data = lake.read(
        "earthscope_iu/stations",
        end=end,
        columns=["station", "end", "label", "lat", "lon"],
    )
    closed = data["end"].values
    sites = {
        f"IU.{code}": {"id": f"IU.{code}", "name": name, "lat": lat, "lon": lon}
        for code, name, lat, lon, open in zip(
            *(data[c].values.tolist() for c in ("station", "label", "lat", "lon")),
            np.isnat(closed) | (closed > _moment(end)),
        )
        if open
    }
    if not sites:
        raise NoData("no seismograph station was open")
    return {
        "source_url": "https://service.earthscope.org/fdsnws/station/1/query"
        "?net=IU&level=station&format=text",
        "description": "Global Seismograph Network (IRIS/USGS). IU sites that "
        f"EarthScope lists as open on {end:%Y-%m-%d}.",
        "stations": [sites[id] for id in sorted(sites)],
    }


# The first feed of each notebook


def weather(lake: Lake, start: datetime, end: datetime, bodies: dict) -> dict:
    columns = ["station", "temperature", "lat", "lon"]
    rows = _read(lake, "iem_metar/reports", start, end, columns)
    saved = _read(lake, "iem_metar/reports_3h", start, end, columns)
    rows, note = _fill(rows, saved, HOUR, start)
    rows = _last_report(rows, "station", 3, end)
    return _sample(
        "Surface weather",
        "Iowa State IEM",
        "https://mesonet.agron.iastate.edu/request/download.phtml",
        "Airport METAR air temperatures over seven days. Latest routine report "
        "per station in each three-hour interval where available." + note,
        "Air temperature",
        "°C",
        {
            "time": rows["time"],
            "lat": rows["lat"],
            "lon": rows["lon"],
            "value": rows["temperature"],
            "label": rows["station"],
            "body": rows["station"],
            "instrument": _same("TEMP", rows),
        },
    )


FLASHES = 110


def lightning(lake: Lake, start: datetime, end: datetime, bodies: dict) -> dict:
    """The old sample took one 20 s file every three hours, so this does as well."""
    craft = ("platform", "==", "GOES-19")
    columns = ["flash", "energy", "lat", "lon"]
    good = [craft, *GOOD]
    rows = _read(lake, "noaa_glm/flashes", start, end, columns, good, closed="left")
    saved = _read(lake, "noaa_glm/weekly_sample", start, end, columns, [craft], "left")
    files = _read(lake, "noaa_glm/granules", start, end, [], [craft], "left")
    pixels = faulty_pixels(lake, craft[2], start, end)
    rows, saved = _without(rows, pixels), _without(saved, pixels)
    if rows is not None:
        rows = _keep(rows, _sampled(rows["time"], start, end))
    # Which minutes were observed is known from the files, also where none flashed.
    rows, note = _fill(rows, saved, MINUTE, start, files and files["time"])
    return _sample(
        "Lightning",
        "NOAA GOES-19",
        "https://registry.opendata.aws/noaa-goes/",
        "GLM flash centroids from the first 20 seconds of every third hour, plus a "
        "sample ten minutes before cutoff, where available. Up to "
        f"{FLASHES} good-quality flashes per sample, evenly spaced in time order. "
        "Energy is measured at the sensor." + fault_note({craft[2]: pixels}) + note,
        "Flash radiant energy",
        "fJ",
        {
            "time": rows["time"],
            "lat": np.round(rows["lat"], 5),
            "lon": np.round(rows["lon"], 5),
            "value": np.round(rows["energy"], 3),
            "label": [f"GOES-19 GLM · {number}" for number in rows["flash"].tolist()],
            **_craft("GOES-19", "GLM", rows, bodies),
        },
    )


def _sampled(time: np.ndarray, start: datetime, end: datetime) -> np.ndarray:
    """At most FLASHES rows of each 20 s sample, evenly spaced."""
    first, width = _moment(start), np.timedelta64(20, "s")
    starts = first + np.arange(0, 168, 3) * HOUR
    starts = np.append(starts, _moment(end) - 10 * MINUTE)
    chosen = []
    for left, right in zip(
        np.searchsorted(time, starts), np.searchsorted(time, starts + width)
    ):
        count = min(right - left, FLASHES)
        if count:
            chosen.append(left + np.arange(count) * (right - left) // count)
    return np.concatenate(chosen) if chosen else np.zeros(0, dtype=int)


def fire(lake: Lake, start: datetime, end: datetime, bodies: dict) -> dict:
    columns = ["frp", "confidence", "lat", "lon"]
    rows = _read(lake, "nasa_firms/detections", start, end, columns, FIRES)
    saved = _read(lake, "nasa_firms/detections_thinned", start, end, columns, FIRES)
    rows, note = _fill(rows, saved, HOUR, start)
    cells = (
        # Intervals are closed on the right, so that they end at the replay's cutoff.
        (_moment(end) - rows["time"]) // (6 * HOUR),
        rows["lat"] // 5,
        rows["lon"] // 5,
    )
    rows = _keep(rows, _best(cells, rows["frp"], rows["time"]))
    return _sample(
        "Fire & Thermal Anomalies",
        "NASA FIRMS",
        "https://firms.modaps.eosdis.nasa.gov/active_fire/",
        "NOAA-20 VIIRS. Strongest nominal or high-confidence detection per 5° cell "
        "every six hours for the past week. Hotspots can include volcanoes and gas "
        "flares. Detections are published up to about three hours after the overpass, "
        "so the newest hours can still be incomplete." + note,
        "Fire radiative power",
        "MW",
        {
            "time": rows["time"],
            "lat": rows["lat"],
            "lon": rows["lon"],
            "value": rows["frp"],
            "label": [
                f"NOAA-20 VIIRS · {word} confidence"
                for word in rows["confidence"].tolist()
            ],
            **_craft("NOAA-20", "VIIRS", rows, bodies),
        },
    )


def earthquake(lake: Lake, start: datetime, end: datetime, bodies: dict) -> dict:
    rows = _read(
        *(lake, "usgs_quakes/events", start, end),
        ["id", "magnitude", "depth", "lat", "lon", "label", "url"],
        [("magnitude", ">=", 2.5)],
    )
    if rows is None:
        raise NoData("no earthquakes were collected")
    return _sample(
        "Earthquakes",
        "USGS",
        "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/2.5_week.geojson",
        "Global earthquake epicenters of magnitude 2.5 or higher from the past week. "
        "Reported magnitudes can use different scales and may be revised."
        + _gap(rows["time"], start),
        "Magnitude",
        "M",
        {
            "time": rows["time"],
            "lat": rows["lat"],
            "lon": rows["lon"],
            "value": rows["magnitude"],
            "label": np.where(rows["label"] == "", rows["id"], rows["label"]),
            "depth_km": rows["depth"],
            "url": rows["url"],
        },
    )


def space_weather(lake: Lake, start: datetime, end: datetime, bodies: dict) -> dict:
    """Two GOES measure the same Sun a few percent apart, so one serves all week."""
    columns, where = ["platform", "flux"], [("flux", ">", 0)]
    rows = _read(lake, "noaa_swpc/xrs", start, end, columns, where, "left")
    saved = _read(lake, "noaa_swpc/xrs_15m", start, end, columns, where, "left")
    quarter = 15 * MINUTE
    choices = []
    for name in _names(rows, saved):
        # Both hold the highest readings of one instrument, so in a quarter of an hour
        # that was collected in part the higher one counts.
        own, note = _fill(_of(rows, name), _of(saved, name), MINUTE, start)
        covered = len(np.unique(_floor(own["time"], quarter)))
        choices.append((covered, name, own, note))
    if not choices:
        raise NoData("no X-ray flux was collected")
    # Where both cover the week alike, the name decides, so the choice holds.
    _, name, rows, note = max(choices, key=lambda choice: choice[:2])
    best = _best((_floor(rows["time"], quarter),), rows["flux"], rows["time"])
    rows = _keep(rows, best)
    return _sample(
        "Space weather",
        "NOAA SWPC",
        "https://www.swpc.noaa.gov/products/goes-x-ray-flux",
        "GOES solar X-ray flux in the 0.1–0.8 nm band. Each point marks the highest "
        f"one-minute reading in a 15-minute interval. All readings are from {name}, "
        "so that two instruments are never mixed." + note,
        "Solar X-ray flux",
        "µW/m²",
        {
            "time": rows["time"],
            "value": np.round(rows["flux"] * 1e6, 5),
            "label": _same(f"{name} XRS", rows),
            **_craft(name, "EXIS", rows, bodies),
        },
    )


RULES = {
    "weather": weather,
    "lightning": lightning,
    "fire": fire,
    "earthquake": earthquake,
    "space_weather": space_weather,
}


# Feeds that only Analysis shows


@dataclass(frozen=True)
class Feed:
    """One column of one dataset, as observations with a value."""

    dataset: str
    value: str
    title: str
    variable: str
    unit: str
    rule: str  # what the rows are, in words, for the description
    where: tuple = ()
    scale: float = 1
    label: str = "platform"
    hours: int | None = None  # keep the last reading of each label in so many hours
    # Computes time, platform, value and label where no stored column will do.
    compute: Callable | None = None


def flash_rate(lake: Lake, start: datetime, end: datetime) -> dict | None:
    """Good flashes per observed minute. Without the count of files, an hour whose
    files were never read would look like an hour without lightning."""
    columns = ["platform", "instrument"]
    files = _read(lake, "noaa_glm/granules", start, end, columns, closed="left")
    good, columns = [("quality", "==", 0)], ["platform", "lat", "lon"]
    flashes = _read(lake, "noaa_glm/flashes", start, end, columns, good, "left")
    parts = []
    for name in _names(files):
        own, flashed = _of(files, name), _of(flashes, name)
        flashed = _without(flashed, faulty_pixels(lake, name, start, end))
        minutes = _per_hour(own, start) / 3  # each file holds 20 s
        counts = _per_hour(flashed, start) if flashed else 0 * minutes
        hours = np.flatnonzero(minutes)
        labels = [f"{name} GLM · {m:.0f} min observed" for m in minutes[hours]]
        parts.append(_hourly(own, start, hours, counts[hours] / minutes[hours], labels))
    return _join(parts)


def thermal_power(lake: Lake, start: datetime, end: datetime) -> dict | None:
    """The power of all detections of each satellite in each hour, added up.

    Detections arrive overpass by overpass. From the hour of the newest one on, more are
    likely to come, and a sum of some of them would look like a drop.
    """
    columns, where = ["platform", "instrument", "frp"], [("frp", ">", 0)]
    rows = _read(lake, "nasa_firms/detections", start, end, columns, where, "left")
    parts = []
    for name in _names(rows):
        own = _of(rows, name)
        power = _per_hour(own, start, own["frp"])
        newest = lake.info("nasa_firms/detections").platforms[name]["last"]
        hours = np.flatnonzero(power)
        hours = hours[hours < (_moment(newest) - _moment(start)) // HOUR]
        labels = [f"{name} {own['instrument'][0]}"] * len(hours)
        parts.append(_hourly(own, start, hours, power[hours], labels))
    return _join(parts)


def _hourly(own, start, hours, values, labels) -> dict:
    """One row for each of these hours, with the satellite of the rows it is made of."""
    return {
        "time": _moment(start) + hours * HOUR,
        "value": values,
        "label": np.array(labels, dtype="T"),
        **{c: own[c][np.zeros_like(hours)] for c in ("platform", "instrument")},
    }


ACTIVE = (("active", "==", True),)
CRAFT = "One-minute readings of the craft that SWPC uses for its forecasts, near L1."
METAR = (
    "Latest routine report per airport that gives this reading, in each "
    "three-hour interval."
)
SITES = {"label": "station", "hours": 3}
PFU = "cm⁻² s⁻¹ sr⁻¹"

# fmt: off
FEEDS = {
    "solar_wind": Feed("noaa_rtsw/wind", "speed", "Solar wind speed", "Proton speed", "km/s", CRAFT, ACTIVE),
    "solar_wind_density": Feed("noaa_rtsw/wind", "density", "Solar wind density", "Proton density", "cm⁻³", CRAFT, ACTIVE),
    "imf_bz": Feed("noaa_rtsw/mag", "bz_gsm", "Interplanetary magnetic field", "Northward field, GSM", "nT", CRAFT, ACTIVE),
    "protons": Feed("noaa_swpc/protons", "flux", "Solar protons", "Proton flux above 10 MeV", PFU, "Five-minute GOES readings.", (("energy", "==", ">=10 MeV"),)),
    "electrons": Feed("noaa_swpc/electrons", "flux", "Radiation belt electrons", "Electron flux above 2 MeV", PFU, "Five-minute GOES readings.", (("energy", "==", ">=2 MeV"),)),
    "geomagnetic_field": Feed("noaa_swpc/magnetometer", "hp", "Magnetic field at GOES", "Northward field", "nT", "One-minute readings, without those flagged for a thruster firing.", (("arcjet_flag", "==", False),)),
    "lightning_rate": Feed("noaa_glm/granules", "flashes", "Flash rate", "Good-quality flashes", "flashes/min", "Good-quality GLM flashes per minute of observation in each hour, marked at its start. Only files that were read count as observation. A pixel that flashes hour after hour by itself is left out. The views of the two satellites overlap.", compute=flash_rate),
    "thermal_power": Feed("nasa_firms/detections", "frp", "Total thermal power", "Fire radiative power, total", "MW", "Power of all nominal and high-confidence detections of each satellite in each hour, marked at its start. It follows the ground track as well as the fires. Hours without a detection are left out, and so are the hour of its newest detection and all later ones, where more may still arrive.", compute=thermal_power),
    "wind_speed": Feed("iem_metar/reports", "wind_speed", "Surface wind", "Wind speed", "m/s", METAR, **SITES),
    "dewpoint": Feed("iem_metar/reports", "dewpoint", "Dew point", "Dew point", "°C", METAR, **SITES),
    "pressure": Feed("iem_metar/reports", "pressure", "Sea level pressure", "Sea level pressure", "hPa", METAR, **SITES),
    "landsat_scenes": Feed("usgs_landsat/scenes", "cloud_cover", "Landsat scenes", "Cloud cover", "%", "One row for each catalogued scene, at its centre, by the time of the image.", label="scene"),
}
# fmt: on


def supplemental(
    lake: Lake, start: datetime, end: datetime, bodies: dict, key: str
) -> dict:
    if key not in FEEDS:
        raise NoData(f"weekly.FEEDS has no entry {key!r}")
    feed = FEEDS[key]
    info = lake.info(feed.dataset)
    if info is None:
        raise NoData(f"{feed.dataset} was never collected")
    if feed.compute:
        rows = feed.compute(lake, start, end)
    else:
        rows = _stored(lake, start, end, feed, json.loads(info.attrs["variables"]))
    if rows is None or not len(rows["time"]):
        raise NoData(f"{feed.dataset} has no such rows in this week")
    # An airport is a body of its own. A craft at L1 is none of the catalog's.
    fixed = feed.label == "station"
    body = [bodies.get(name) for name in rows["platform"].tolist()]
    return _sample(
        feed.title,
        info.attrs["attribution"],
        info.attrs["url"],
        f"{feed.rule}{_gap(rows['time'], start)}",
        feed.variable,
        feed.unit,
        {
            "time": rows["time"],
            **{c: np.round(rows[c], 5) for c in ("lat", "lon") if c in rows},
            "value": [float(f"{v:.6g}") for v in (rows["value"] * feed.scale).tolist()],
            "label": rows["label"],
            "platform": None if fixed else rows["platform"],
            "body": rows["label"] if fixed else body if any(body) else None,
            "instrument": rows.get("instrument"),
        },
    )


def _stored(lake, start, end, feed, offered) -> dict | None:
    extra = [c for c in ("lat", "lon", "instrument") if c in offered]
    columns = list(dict.fromkeys([feed.value, feed.label, "platform", *extra]))
    rows = _read(lake, feed.dataset, start, end, columns, feed.where)
    if rows is None:
        return None
    rows |= {"value": rows[feed.value], "label": rows[feed.label]}
    rows = _keep(rows, np.isfinite(rows["value"]))
    return _last_report(rows, "label", feed.hours, end) if feed.hours else rows


# Rows as plain arrays, in time order


def _read(lake, id, start, end, columns, where=(), closed="right") -> dict | None:
    """The week's rows. Closed on one side only, a reading falls in one week."""
    data = load(lake, id, start=start, end=end, where=where, columns=columns)
    if data is None:
        return None
    rows = {name: data[name].values for name in ("time", *columns)}
    if "lat" in rows:
        # The store refuses a whole batch for one row without a place.
        rows = _keep(rows, np.isfinite(rows["lat"]) & np.isfinite(rows["lon"]))
    if closed == "right":
        return _keep(rows, rows["time"] > _moment(start))
    if closed == "left":
        return _keep(rows, rows["time"] < _moment(end))
    return rows


def _keep(rows: dict, chosen: np.ndarray) -> dict:
    return {name: values[chosen] for name, values in rows.items()}


def _without(rows: dict | None, pixels: np.ndarray) -> dict | None:
    """The flashes that do not come from a faulty pixel."""
    return rows and _keep(rows, is_real(rows["lat"], rows["lon"], pixels))


def _join(parts: list[dict]) -> dict | None:
    if not parts:
        return None
    rows = {c: np.concatenate([part[c] for part in parts]) for c in parts[0]}
    return _keep(rows, np.argsort(rows["time"], kind="stable"))


def _names(*tables) -> list[str]:
    return sorted({str(n) for t in tables if t for n in np.unique(t["platform"])})


def _of(rows, name) -> dict | None:
    """The rows of one platform, None where it has none."""
    if rows is None:
        return None
    own = rows["platform"] == name
    return _keep(rows, own) if own.any() else None


def _fill(rows, saved, step, start, covered=None) -> tuple[dict, str]:
    """Add samples of the old collectors where nothing was collected since.

    Both come from the same provider. An interval of length `step` that holds any
    collected row, or any of the `covered` times, therefore takes none of the others,
    and no reading counts twice. Also returns a sentence for the description.
    """
    if covered is None:
        covered = rows["time"] if rows else np.zeros(0, dtype="datetime64[us]")
    if saved:
        seen = np.isin(_floor(saved["time"], step), _floor(covered, step))
        saved = _keep(saved, ~seen)
    parts = [part for part in (rows, saved) if part and len(part["time"])]
    if not parts:
        raise NoData("nothing was collected in this week")
    joined, note = _join(parts), ""
    if saved and len(saved["time"]):
        note = (
            f" Up to {_date(saved['time'][-1])}, hours that were not collected come "
            "from an earlier sample with the same rule, whose intervals can begin at "
            "other hours."
        )
    return joined, note + _gap(joined["time"], start)


def _gap(time: np.ndarray, start: datetime) -> str:
    """Say where a feed is silent, so that nobody takes those hours for quiet ones."""
    if not len(time):
        return ""
    times, note = np.unique(time), ""
    if times[0] - _moment(start) >= LATE:
        note += f" The readings of this week begin on {_date(times[0])}."
    if len(holes := np.flatnonzero(np.diff(times) >= LATE)):
        spans = [f"from {_date(times[i])} to {_date(times[i + 1])}" for i in holes]
        note += f" There are no readings {' and '.join(spans)}."
    if _moment(start + WEEK) - times[-1] >= LATE:
        note += f" The readings end on {_date(times[-1])}."
    return note


def _best(groups: tuple, value: np.ndarray, time: np.ndarray) -> np.ndarray:
    """The row of each group with the highest value, the earliest if several have it."""
    order = np.lexsort((-time.astype("datetime64[us]").astype("int64"), value, *groups))
    last = np.ones(len(order), dtype=bool)
    last[:-1] = False
    for group in groups:
        last[:-1] |= group[order][1:] != group[order][:-1]
    return np.sort(order[last])


def _last_report(rows: dict, column: str, hours: int, end: datetime) -> dict:
    """The last row of each station in every interval, counted back from the end."""
    _, station = np.unique(rows[column], return_inverse=True)
    slot = (_moment(end) - rows["time"]) // (hours * HOUR)
    return _keep(rows, _best((station, slot), rows["time"], rows["time"]))


def _per_hour(rows: dict, start: datetime, weights=None) -> np.ndarray:
    hours = (rows["time"] - _moment(start)) // HOUR
    return np.bincount(hours, weights, minlength=WEEK // timedelta(hours=1))


def _floor(time: np.ndarray, step: np.timedelta64) -> np.ndarray:
    return time.astype("datetime64[us]").astype("int64") // step.astype(
        "timedelta64[us]"
    ).astype("int64")


# Documents


def _same(text: str, rows: dict) -> list[str]:
    return [text] * len(rows["time"])


def _craft(name: str, instrument: str, rows: dict, bodies: dict) -> dict:
    """Whose reading it is. The body stays out when its satellite is switched off."""
    found = {"platform": _same(name, rows), "instrument": _same(instrument, rows)}
    return found | ({"body": _same(bodies[name], rows)} if name in bodies else {})


def _sample(
    title, agency, source_url, description, variable, unit, columns: dict
) -> dict:
    """The document of one feed. A column that is None does not apply to it."""
    columns = {
        "lat": None,
        "lon": None,
        **columns,
        "time": [f"{t}Z" for t in np.datetime_as_string(columns["time"], unit="ms")],
    }
    count = len(columns["time"])
    if not count:
        raise NoData("no reading of this week fits the rule")
    lists = {}
    for name, values in columns.items():
        if values is None:
            # The format wants these two on every record.
            if name in ("lat", "lon"):
                lists[name] = [None] * count
            continue
        lists[name] = _plain(values)
    return {
        "title": title,
        "agency": agency,
        "source_url": source_url,
        "description": description,
        "variable": variable,
        "unit": unit,
        "records": [dict(zip(lists, row)) for row in zip(*lists.values(), strict=True)],
    }


def _plain(values):
    """Python values for JSON, which has no word for a missing number but null."""
    if isinstance(values, np.ndarray) and values.dtype.kind == "f":
        values = np.where(np.isnan(values), None, values)
    if isinstance(values, np.ndarray | np.generic):
        return values.tolist()
    return None if isinstance(values, float) and isnan(values) else values


def _moment(time: datetime) -> np.datetime64:
    """Stored times are UTC without saying so."""
    return np.datetime64(int(time.timestamp() * 1e6), "us")


def _iso(time: datetime) -> str:
    return f"{_moment(time).astype('datetime64[s]')}Z"


def _date(time: np.datetime64) -> str:
    return spoken(time.astype("datetime64[s]").item())
