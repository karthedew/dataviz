"""The weekly event documents, made from the lake: flares, volcanoes and storms.

Each function returns the JSON document of the same name in `data/`, for the week
between two UTC datetimes. The selection rules are those of the collectors in
`scripts/observations`, because the pages describe them. A dataset that was never
collected leaves its part empty, and the description says so.
"""

import json
import re
import unicodedata
from datetime import datetime, timedelta
from math import isnan

import numpy as np
import xarray as xr

from ..config.catalog import ROOT
from ..science.volcanology import nearby
from ..storage.lake import Lake
from .weekly_common import (
    FIRES,
    GOOD,
    fault_note,
    faulty_pixels,
    is_real,
    load,
    naive,
    read_until,
    spoken,
    spoken_place,
)

DATA = ROOT / "data"
DAY = timedelta(days=1)
MOMENT = timedelta(seconds=1)

# A satellite crosses an ocean without a fire. A longer silence is a gap.
LATE = np.timedelta64(3, "h")


def _rows(data: xr.Dataset | None) -> list[dict]:
    """Rows in time order, with None for what is missing."""
    if data is None:
        return []
    columns = {name: data[name].values.tolist() for name in data.variables}
    return [
        {k: None if v == "" or _is_nan(v) else v for k, v in zip(columns, row)}
        for row in zip(*columns.values())
    ]


def _is_nan(value) -> bool:
    return isinstance(value, float) and isnan(value)


def _iso(time: datetime, precision="auto") -> str:
    return naive(time).isoformat(timespec=precision) + "Z"


# Solar flares, regions and the forecast

SWPC = "https://services.swpc.noaa.gov/"
EVENTS = SWPC + "json/edited_events.json"


def solar_events(lake: Lake, start: datetime, end: datetime) -> dict:
    """Flares by the time of their peak, with the regions and forecast in force."""
    regions = _regions(lake, start, end)
    where = [("preferred", "==", True), ("peak", ">=", start), ("peak", "<", end)]
    reports = _rows(load(lake, "noaa_swpc/flares", end=end, where=where))
    # Rows stored before the adapter matched reports that name different regions can
    # hold one flare twice. The lower satellite number comes last and wins.
    reports.sort(key=lambda row: row["platform"], reverse=True)
    flares = (
        _flare(row, regions, end) for row in reports if row["time"] <= row["peak"]
    )
    events = {flare["id"]: flare for flare in flares}
    description = (
        "Preliminary SWPC X-ray events selected by peak time. Paired GOES reports "
        "prefer the lower satellite number. Coordinates are heliographic degrees, "
        "north and west positive. Locations use the X-ray report, then the optical "
        "report for the same event, peak and region, then the nearest daily center "
        "of the assigned NOAA region within 24 hours as a proxy. Region areas are "
        "in millionths of a solar hemisphere. Forecasts use separately issued "
        "whole-disk flare and proton probabilities in percent and the daily "
        "maximum of the three-hour Kp table."
    )
    covered = read_until(lake, "noaa_swpc", end)
    if lake.info("noaa_swpc/flares") is None:
        description += " The flare reports of this week were not collected."
    elif covered < end:
        description += f" The reports were last read on {spoken(covered)}."
    return {
        "start": _iso(start),
        # The page counts flares up to here, so that no unread day looks quiet.
        "end": _iso(max(covered, start + MOMENT)),
        "events": sorted(events.values(), key=lambda event: event["peak"]),
        "regions": regions,
        "forecast": _forecast(lake, start, end),
        "geomagnetic": _geomagnetic(lake, start, end),
        "sources": [
            {"name": "NOAA SWPC edited events", "url": EVENTS},
            {
                "name": "NOAA SWPC solar regions",
                "url": SWPC + "json/solar_regions.json",
            },
            {
                "name": "NOAA SWPC whole-disk predictions",
                "url": SWPC + "text/3-day-solar-geomag-predictions.txt",
            },
            {
                "name": "NOAA SWPC three-day outlook",
                "url": SWPC + "text/3-day-forecast.txt",
            },
            {
                "name": "NOAA planetary Kp",
                "url": SWPC + "products/noaa-planetary-k-index.json",
            },
            {"name": "NOAA 27-day outlook", "url": SWPC + "text/27-day-outlook.txt"},
        ],
        "description": description,
    }


def _regions(lake, start, end) -> list[dict]:
    reports = [
        {
            "id": row["region"],
            "time": _iso(row["time"]),
            **_position(row),
            "area": row["area"],
            "spots": row["spots"],
            "magnetic": row["magnetic"],
            "classification": row["spot_class"],
        }
        for row in _rows(load(lake, "noaa_swpc/regions", start=start, end=end))
    ]
    return sorted(reports, key=lambda report: (report["time"], report["id"]))


def _flare(row, regions, end) -> dict:
    """A stand-in position comes from the regions of this document, so that the two
    always agree. The lake may have used a report from before the week."""
    peak = row["peak"]

    def apart(report):
        return abs(datetime.fromisoformat(report["time"]).replace(tzinfo=None) - peak)

    near = [r for r in regions if r["id"] == row["region"] and apart(r) <= DAY]
    report = min(near, key=apart, default=None)
    source = row["position_source"]
    place = _position(row)
    if source not in ("event", "optical"):
        source = "region" if report else None
        place = {key: report and report[key] for key in place}
    stop = row["end"]
    return {
        "id": "-".join(filter(None, (f"{peak:%Y%m%dT%H%M%S}", row["event"]))),
        "start": _iso(row["time"]),
        "peak": _iso(peak),
        "end": _iso(stop) if stop and peak <= stop <= naive(end) else None,
        "class": row["flare_class"],
        "observatory": row["platform"].replace("GOES-", "G"),
        "region": row["region"],
        "region_time": report and report["time"],
        "position_source": source,
        **place,
        "source_url": EVENTS,
    }


def _position(row) -> dict:
    """Degrees, and the code that SWPC prints for them, such as N18W42."""
    lat, lon = row["hg_lat"], row["hg_lon"]
    if lat is None or lon is None:
        return {"location": None, "lat": None, "lon": None}
    lat, lon = round(lat), round(lon)
    code = (
        f"{'S' if lat < 0 else 'N'}{abs(lat):02}{'E' if lon < 0 else 'W'}{abs(lon):02}"
    )
    return {"location": code, "lat": lat, "lon": lon}


def _geomagnetic(lake, start, end):
    # NOAA timestamps denote the beginning of the measured three-hour bin.
    observed = load(
        lake, "noaa_kp/observations", start=start, end=end - timedelta(hours=3)
    )
    outlook = _rows(load(lake, "noaa_kp/outlook", start=end - 27 * DAY, end=end))
    issued = max((row["time"] for row in outlook), default=None)
    return {
        "end": _iso(end),
        "observed": {_iso(row["time"]): row["kp"] for row in _rows(observed)},
        "issued": _iso(issued) if issued else None,
        "outlook": {
            row["day"].date().isoformat(): row["kp"]
            for row in outlook
            if row["time"] == issued
        },
    }


def _forecast(lake, start, end) -> dict:
    """The newest issue of each bulletin, matched by the day that is forecast."""
    rows = _rows(load(lake, "noaa_swpc/forecast", start=start, end=end))
    issued, tables = {}, {}
    for product in ("3-day predictions", "3-day forecast"):
        issues = [row for row in rows if row["product"] == product]
        newest = issued[product] = max((row["time"] for row in issues), default=None)
        tables[product] = {
            row["day"].date().isoformat(): row
            for row in issues
            if row["time"] == newest
        }
    chances, kp = tables.values()
    # Earlier collections kept just daily maxima. Don't pair them with
    # intervals from a different issue, even if the valid dates overlap.
    intervals = _rows(load(lake, "noaa_swpc/kp_3h", start=start, end=end))
    return {
        **{
            name: time and _iso(time)
            for name, time in zip(("issued", "kp_issued"), issued.values())
        },
        "kp_intervals": {
            _iso(row["valid"]): row["kp"]
            for row in intervals
            if row["time"] == issued["3-day forecast"]
        },
        "days": [
            {
                "date": date,
                "c": None,
                "kp": kp.get(date, {}).get("kp"),
                "m": chances.get(date, {}).get("class_m"),
                "x": chances.get(date, {}).get("class_x"),
                "proton": chances.get(date, {}).get("proton"),
            }
            for date in sorted(chances.keys() | kp.keys())
        ],
    }


# Volcano notices

HANS = "https://volcanoes.usgs.gov/hans-public/"
ELEVATED = {"ADVISORY", "WATCH", "WARNING"}
# HANS names both the notice and its aviation copy. Only the notice is stored.
KINDS = {"VAN/VONA": "Volcano Activity Notice"}


def volcanoes(lake: Lake, start: datetime, end: datetime) -> dict:
    """The seven saved summits, every other volcano on alert, and their notices."""
    saved = json.loads((DATA / "volcanoes.json").read_text(encoding="utf-8"))
    notices = [
        row
        for row in _rows(load(lake, "usgs_hans/notices", start=start, end=end))
        if row["vnum"] and row["time"] < naive(end)
    ]
    sites = saved["volcanoes"]
    sites = sites + _on_alert(lake, notices, {site["vnum"] for site in sites})
    ids = {site["vnum"]: site["id"] for site in sites}
    # Headlines written by hand stay with the notice they were written for.
    reviewed = {(r["volcano"], r["notice_id"]): r for r in saved["reports"]}
    reports = []
    for row in notices:
        if row["vnum"] not in ids:
            continue
        kind = KINDS.get(row["type"], row["type"])
        report = {
            "volcano": ids[row["vnum"]],
            "time": _iso(row["time"], "seconds"),
            "type": kind,
            "title": f"{row['observatory']} · {kind}",
            "summary": row["summary"] or "",
            "url": row["url"],
            "notice_id": row["notice"],
            "scope": row["scope"],
            "alert": row["alert"],
            "color": row["color"],
        }
        copy = reviewed.get((report["volcano"], report["notice_id"]), {})
        if copy.get("reviewed"):
            report |= {key: copy[key] for key in ("title", "summary", "reviewed")}
        reports.append(report)
    description = (
        "USGS observatory notices by publication time in UTC. A notice can cover "
        "multiple volcanoes. Updates include routine monitoring and do not count "
        "eruptions. Seven volcanoes are always listed, and any other U.S. volcano "
        "while its latest alert level this week is above normal."
    )
    # The page compares this time with the week and then says that its reports are
    # incomplete, instead of saying that there were none.
    covered = read_until(lake, "usgs_hans", end)
    if lake.info("usgs_hans/notices") is None:
        description += " The notices of this week were not collected."
        covered = start
    elif covered < end:
        description += f" The notices were last read on {spoken(covered)}."
    covered = max(covered, start + MOMENT)
    return {
        "start": _iso(start),
        "end": _iso(covered),
        "source_url": HANS,
        "catalog_url": HANS + "api/volcano/getUSVolcanoes",
        "description": description,
        "volcanoes": sites,
        "reports": sorted(reports, key=lambda r: (r["time"], r["volcano"])),
    }


def _on_alert(lake, notices, listed) -> list[dict]:
    """Volcanoes above NORMAL that are not listed yet, by name.

    A regional notice may mention a volcano without stating a level. That does not
    lower its alert, so the latest notice that states one decides.
    """
    latest = {row["vnum"]: row for row in notices if row["alert"]}
    known = {row["vnum"]: row for row in _rows(load(lake, "usgs_hans/volcanoes"))}
    sites = []
    for number, notice in latest.items():
        if number in listed or notice["alert"] not in ELEVATED:
            continue
        facts = known.get(number, {})
        height = notice["elevation"]
        sites.append(
            {
                "id": _slug(notice["volcano"]),
                "name": notice["volcano"],
                "region": (facts.get("region") or "").replace("Hawaii", "Hawaiʻi"),
                "lat": notice["lat"],
                "lon": notice["lon"],
                "url": facts.get("url") or HANS,
                "vnum": number,
                "observatory": notice["observatory"],
                "elevation_m": None if height is None else round(height),
            }
        )
    return sorted(sites, key=lambda site: site["name"])


def _slug(name: str) -> str:
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")


# Heat and earthquakes near the volcanoes

RADIUS_KM = 50


def volcano_events(lake: Lake, start: datetime, end: datetime, catalog: dict) -> dict:
    """Every detection and earthquake near a volcano of the `volcanoes` document."""
    sites = catalog["volcanoes"]
    return {
        "start": _iso(start),
        "end": _iso(end),
        "fire": _fire(lake, start, end, sites),
        "earthquake": _earthquakes(lake, start, end, sites),
    }


def _fire(lake, start, end, sites) -> dict:
    rows, history = _near(
        *(lake, "nasa_firms/detections", "nasa_firms/summit_pixels", start, end),
        *(sites, FIRES, "pixels near seven of the volcanoes"),
    )
    return {
        "title": "Regional thermal anomalies",
        "agency": "NASA FIRMS",
        "source_url": "https://firms.modaps.eosdis.nasa.gov/active_fire/",
        "description": (
            f"NOAA-20 VIIRS pixels within {RADIUS_KM} km of a listed volcano. "
            "Includes nominal and high-confidence detections with positive power. "
            f"Heat sources can include wildfires and industrial activity.{history}"
        ),
        "variable": "Fire radiative power",
        "unit": "MW",
        "records": [
            {
                **_record(row, row["frp"]),
                "label": f"NOAA-20 VIIRS · {row['confidence']} confidence",
                "platform": "NOAA-20",
            }
            for row in rows
        ],
    }


def _earthquakes(lake, start, end, sites) -> dict:
    # An event without a magnitude compares false.
    where = [("magnitude", ">", -10)]
    rows, history = _near(
        *(lake, "usgs_quakes_all/events", "usgs_quakes/events", start, end, sites),
        *(where, "earthquakes of magnitude 2.5 or above"),
    )
    return {
        "title": "Regional earthquakes",
        "agency": "USGS",
        "source_url": "https://earthquake.usgs.gov/earthquakes/feed/v1.0/geojson.php",
        "description": (
            f"Earthquake epicenters within {RADIUS_KM} km of a listed volcano, "
            "at every magnitude the USGS reports. Proximity alone does not establish "
            f"a volcanic cause.{history}"
        ),
        "variable": "Magnitude",
        "unit": "M",
        "records": [
            {
                **_record(row, row["magnitude"]),
                "label": row["label"] or row["id"],
                "url": row["url"],
                "depth_km": row["depth"],
            }
            for row in rows
        ],
    }


def _near(lake, live, old, start, end, sites, where, stand_in):
    """Rows near any site, and a sentence for each gap in what `live` covers.

    `live` is global, so hours without a single row mean that nothing was
    collected. Only there `old` is used, so that nothing is counted twice.
    """
    parts = [load(lake, id, start=start, end=end, where=where) for id in (live, old)]
    live_times, old_times = (
        np.array([], "datetime64[us]") if part is None else part.time.values
        for part in parts
    )
    ends = [np.datetime64(naive(time), "us") for time in (start, end)]
    edges = np.concatenate((ends[:1], live_times, ends[1:]))
    used = np.zeros(len(old_times), dtype=bool)
    history = ""
    for gap in np.flatnonzero(np.diff(edges) > LATE):
        first, last = edges[gap], edges[gap + 1]
        inside = (old_times > first) & (old_times < last)
        used |= inside
        holds = f"The list holds only {stand_in}" if inside.any() else "It has no data"
        history += f" {holds} from {spoken(first.item())} to {spoken(last.item())}."
    if parts[1] is not None:
        parts[1] = parts[1].isel(obs=used)
    rows = []
    for data in filter(lambda part: part is not None, parts):
        data = data.assign_coords(row=("obs", np.arange(data.sizes["obs"])))
        close = [nearby(data, site, RADIUS_KM).row.values for site in sites]
        # The week is open at its start, as in the other samples.
        close = data.isel(obs=np.unique(np.concatenate(close)))
        rows += [row for row in _rows(close) if row["time"] > naive(start)]
    return sorted(rows, key=lambda row: row["time"]), history


def _record(row, value) -> dict:
    return {
        "time": _iso(row["time"], "milliseconds"),
        "lat": row["lat"],
        "lon": row["lon"],
        "value": value,
    }


# Thunderstorms

HALF_WIDTH = 0.7  # degrees, as in the saved regions
APART = 5  # degrees between two centers, in latitude or longitude
CELL = 0.5
MOST_STORMS = 4
MIN_FLASHES = 100
# The page embeds every flash, the saved ones included.
MOST_ROWS = 10_000


def storms(lake: Lake, start: datetime, end: datetime) -> dict:
    """The four saved regions, led by the strongest storms GOES saw most recently."""
    saved = json.loads((DATA / "storms.json").read_text(encoding="utf-8"))
    recent, left_out = [], 0
    pixels = {name: faulty_pixels(lake, name, start, end) for name in _observers(lake)}
    room = MOST_ROWS - len(saved["records"])
    for storm in _newest_storms(lake, start, end, pixels):
        if len(storm["rows"]) <= room:
            recent.append(storm)
            room -= len(storm["rows"])
        else:
            left_out += 1
    records = [
        {
            **_record(row, round(row["energy"], 3)),
            "lat": round(row["lat"], 5),
            "lon": round(row["lon"], 5),
            "label": f"{row['platform']} GLM · {row['flash']}",
            "platform": row["platform"],
            "storm": storm["id"],
        }
        for storm in recent
        for row in storm["rows"]
    ]
    seen_by = {r["platform"] for r in (*saved["records"], *records)}
    if recent:
        news = (
            "The regions named by their coordinates are recent. They are the most "
            "active places in the newest unbroken stretch of GLM files with such "
            f"activity: at most {MOST_STORMS}, at least {APART}° apart and with "
            f"{MIN_FLASHES} flashes or more each. GLM is collected from :45 to :05 of "
            "each hour, so a recent window lasts 20 minutes or less. Each shows only "
            "the satellite that counted more flashes there."
        )
    elif lake.info("noaa_glm/flashes") is None:
        news = "No recent flashes were collected."
    else:
        news = f"No recent place had {MIN_FLASHES} flashes."
    if left_out:
        news += (
            f" All regions together hold at most {MOST_ROWS:,} flashes, and "
            f"{left_out} of the strongest did not fit and were left out."
        )
    return {
        **saved,
        "agency": f"NOAA {' and '.join(sorted(seen_by))}",
        "description": (
            "GLM flash centroids in fixed study windows. Each point marks a "
            "good-quality flash by first-event time and radiant energy at the sensor. "
            "The four saved regions in South America cover one hour of 15 December "
            f"2026, seen by GOES-19. {news}{fault_note(pixels)}"
        ),
        "records": saved["records"] + records,
        # The first one opens with the page.
        "storms": [
            *({k: v for k, v in storm.items() if k != "rows"} for storm in recent),
            *saved["storms"],
        ],
    }


def _observers(lake) -> list[str]:
    info = lake.info("noaa_glm/flashes")
    return sorted(info.platforms) if info else []


def _newest_storms(lake, start, end, pixels) -> list[dict]:
    """The strongest storms of the newest stretch that has any, the strongest first."""
    for stretch in reversed(_stretches(lake, start, end)):
        found = [storm for run in stretch for storm in _run_storms(lake, *run, pixels)]
        found.sort(key=lambda storm: len(storm["rows"]), reverse=True)
        chosen = []
        for storm in found:
            # The other satellite sees the same storm a little displaced.
            if all(_is_apart(storm["center"], other["center"]) for other in chosen):
                chosen.append(storm)
        if chosen:
            return chosen[:MOST_STORMS]
    return []


def _stretches(lake, start, end) -> list[list[tuple]]:
    """Unbroken runs of GLM files as (platform, first, last), the overlapping together.

    A window must not hide a gap, because the page counts flashes per minute.
    """
    files = load(lake, "noaa_glm/granules", start=start, end=end)
    if files is None:
        return []
    end = np.datetime64(naive(end))
    runs = []
    for platform in np.unique(files.platform.values):
        mine = files.isel(obs=files.platform.values == platform)
        opens, closes = mine.time.values, np.minimum(mine.end.values, end)
        # The file times differ by a fraction of a second.
        breaks = np.flatnonzero(opens[1:] - closes[:-1] > np.timedelta64(1, "s"))
        firsts, lasts = opens[[0, *(breaks + 1)]], closes[[*breaks, -1]]
        runs += [(str(platform), *run) for run in zip(firsts, lasts) if run[0] < run[1]]
    stretches = []
    for run in sorted(runs, key=lambda run: run[1]):
        if stretches and run[1] < max(last for _, _, last in stretches[-1]):
            stretches[-1].append(run)
        else:
            stretches.append([run])
    return stretches


def _run_storms(lake, platform, first, last, pixels) -> list[dict]:
    """Every place where one satellite saw enough flashes during one run."""
    flashes = load(
        lake,
        "noaa_glm/flashes",
        start=first,
        end=last - np.timedelta64(1, "us"),
        where=[("platform", "==", platform), *GOOD],
        columns=["time", "lat", "lon", "platform", "flash", "energy"],
    )
    if flashes is None:
        return []
    real = is_real(flashes.lat.values, flashes.lon.values, pixels.get(platform, ()))
    flashes = flashes.isel(obs=real)
    lat, lon = flashes.lat.values, flashes.lon.values
    _, which, counts = np.unique(
        np.floor(np.column_stack((lat, lon)) / CELL),
        axis=0,
        return_inverse=True,
        return_counts=True,
    )
    # A region reaches over four cells at most each way, so one of them must hold
    # this share of its flashes.
    enough = MIN_FLASHES / 4**2
    found = []
    for cell in np.flatnonzero(counts >= enough):
        inside = which == cell
        # A cell may hold one side of a storm only, so look again from its middle.
        for _ in range(2):
            near = lon[inside][0]
            center = [
                round(float(lat[inside].mean()), 1),
                round(float(_turn(near + _turn(lon[inside] - near).mean())), 1),
            ]
            inside = np.abs(lat - center[0]) <= HALF_WIDTH
            inside &= np.abs(_turn(lon - center[1])) <= HALF_WIDTH
        if inside.sum() >= MIN_FLASHES:
            found.append(
                {
                    **_name(first.item(), *center),
                    "center": center,
                    "start": _iso(first.item()),
                    "end": _iso(last.item()),
                    "rows": _rows(flashes.isel(obs=inside)),
                }
            )
    return found


def _name(time, lat, lon) -> dict:
    """The id goes into page addresses, so it never means another storm later."""
    north, east = "S" if lat < 0 else "N", "W" if lon < 0 else "E"
    point = f"{north}{abs(lat) * 10:.0f}{east}{abs(lon) * 10:.0f}"
    return {
        "id": f"{time:%Y%m%dT%H%M}-{point}",
        # Cluster names keep only what comes before a comma, so there is none.
        "title": f"Near {spoken_place(lat, lon)}",
    }


def _turn(degrees):
    """The shorter way round, across the 180th meridian too."""
    return (degrees + 180) % 360 - 180


def _is_apart(one, other) -> bool:
    (lat, lon), (lat2, lon2) = one, other
    return abs(lat - lat2) >= APART or abs(_turn(lon - lon2)) >= APART
