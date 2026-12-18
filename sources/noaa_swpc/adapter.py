# /// script
# requires-python = ">=3.14"
# dependencies = []
# ///
"""SWPC flare reports, sunspot regions and the two forecast bulletins.

Heliographic longitude is positive to the west, as in the location codes. The
feed's own `longitude` number is positive to the east.

Both monthly feeds drop their oldest rows, regions before events. What was stored
earlier therefore still counts: a flare keeps its position, and the report of the
other satellite, after the feed has forgotten them.
"""

import json
import re
from datetime import UTC, datetime, timedelta

import numpy as np

DAY = timedelta(days=1)
SWPC = "NOAA SWPC"

# The core decodes the files of one run in one process, in the order of source.toml.
_regions = []


def decode(path, meta):
    text = path.read_text(encoding="utf-8")
    feed = meta["set"]["feed"]
    if feed == "regions":
        _regions[:] = region_reports(json.loads(text), meta["end"])
        return {"regions": _table(_regions, REGION)}
    if feed == "flares":
        known = meta["context"]
        regions = _stored(known["noaa_swpc/regions"]) + _regions
        earlier = _stored(known["noaa_swpc/flares"])
        return {"flares": _table(flares(json.loads(text), regions, earlier), FLARE)}
    if feed == "predictions":
        return {"forecast": _table(predictions(text), FORECAST)}
    days, intervals = outlook(text)
    return {
        "forecast": _table(days, FORECAST),
        "kp_3h": _table(intervals, ("time", "platform", "valid", "kp")),
    }


REGION = (
    *("time", "platform", "hg_lat", "hg_lon", "region", "area", "spots"),
    *("magnetic", "spot_class", "c_flares", "m_flares", "x_flares"),
)
FLARE = (
    *("time", "end", "peak", "platform", "hg_lat", "hg_lon", "event", "flare_class"),
    *("peak_flux", "fluence", "region", "position_source", "preferred"),
)
FORECAST = (
    *("time", "platform", "product", "day", "class_m", "class_x", "proton", "kp"),
)
# Where a flare's position comes from, the best first.
SOURCES = ("event", "optical", "region", "")
TIMES = {"time", "end", "peak", "day", "valid"}
TEXTS = {
    *("platform", "region", "magnetic", "spot_class", "event", "flare_class"),
    *("position_source", "product"),
}


def _table(rows, names):
    """Columns of one kind each. What a row lacks is NaN, NaT or empty text."""
    columns = {}
    for name in names:
        values = [row.get(name) for row in rows]
        if name in TIMES:
            naive = [value and value.replace(tzinfo=None) for value in values]
            columns[name] = np.array(naive, dtype="datetime64[us]")
        elif name in TEXTS:
            columns[name] = np.array([str(value or "") for value in values], "U")
        elif name == "preferred":
            columns[name] = np.array(values, dtype=bool)
        else:
            columns[name] = np.array(values, dtype=float)
    return columns


def _stored(columns):
    """Rows of a dataset as the functions below make them."""
    names = [name for name in (*REGION, *FLARE) if name in columns]
    rows = []
    for values in zip(*(columns[name].tolist() for name in names)):
        row = dict(zip(names, values))
        for name in TIMES & row.keys():
            row[name] = row[name] and row[name].replace(tzinfo=UTC)
        rows.append(row)
    return rows


def position(code):
    """Read a location such as N18W42. Off-disk positions are printed as N18W0*."""
    match = re.fullmatch(r"([NS])(\d{2})([EW])(\d{2})", (code or "").strip())
    if not match or int(match[2]) > 90 or int(match[4]) > 90:
        return None
    return {
        "hg_lat": int(match[2]) * (1 if match[1] == "N" else -1),
        "hg_lon": int(match[4]) * (1 if match[3] == "W" else -1),
    }


def region_reports(rows, now):
    """Positions hold at 24:00 UTC of the observed day. A day still under way has
    only a provisional row, which is left for a later run."""
    reports = []
    for row in rows:
        time = stamp(row["observed_date"]) + DAY
        place = position(row["location"])
        if place and time <= now:
            reports.append(
                {
                    "time": time,
                    "platform": SWPC,
                    **place,
                    "region": str(row["region"]),
                    "area": row["area"],
                    "spots": row["number_spots"],
                    "magnetic": row["mag_class"],
                    "spot_class": row["spot_class"],
                    "c_flares": row["c_xray_events"],
                    "m_flares": row["m_xray_events"],
                    "x_flares": row["x_xray_events"],
                }
            )
    return sorted(reports, key=lambda report: report["time"])


def flares(rows, regions, earlier):
    """Every GOES report, with the best position SWPC published for the flare."""
    reports = [
        row
        for row in rows
        if row["type"] == "XRA" and row["max_datetime"] and row["particulars1"]
    ]
    optical = {}
    for row in rows:
        place = position(row["location"])
        if row["type"] == "FLA" and row["region"] and row["max_datetime"] and place:
            key = row["bin"], row["max_datetime"], row["region"]
            optical.setdefault(key, []).append((row["quality"], place))
    before = {(event["platform"], event["peak"]): event for event in earlier}
    events = []
    for row in reports:
        peak = stamp(row["max_datetime"])
        platform = row["observatory"].replace("G", "GOES-")
        place, source = position(row["location"]), "event"
        key = row["bin"], row["max_datetime"], row["region"]
        if not place and key in optical:
            place, source = max(optical[key], key=lambda item: item[0])[1], "optical"
        if not place:
            near = [
                report
                for report in regions
                if report["region"] == str(row["region"])
                and abs(report["time"] - peak) <= DAY
            ]
            place = min(near, key=lambda r: abs(r["time"] - peak), default=None)
            source = "region" if place else ""
        known = before.get((platform, peak))
        if known and SOURCES.index(known["position_source"]) < SOURCES.index(source):
            place, source = known, known["position_source"]
        events.append(
            {
                "time": stamp(row["begin_datetime"]),
                "end": stamp(row["end_datetime"]) if row["end_datetime"] else None,
                "peak": peak,
                "platform": platform,
                "hg_lat": place and place["hg_lat"],
                "hg_lon": place and place["hg_lon"],
                "event": str(row["bin"] or ""),
                "flare_class": row["particulars1"].strip(),
                "peak_flux": row["particulars10"],
                "fluence": row["particulars2"],
                "region": str(row["region"] or ""),
                "position_source": source,
            }
        )
    if not events:
        return []
    listed = {(event["platform"], event["peak"]) for event in events}
    gone = [
        event
        for event in earlier
        if event["preferred"] and (event["platform"], event["peak"]) not in listed
    ]
    # Within its period the feed is right, also about a report it has withdrawn or
    # given another peak. The stored one stays, but no longer counts.
    oldest = min(stamp(row["begin_datetime"]) for row in rows)
    withdrawn = [event for event in gone if event["time"] > oldest]
    kept = distinct([event for event in gone if event["time"] <= oldest] + events)
    for event in events:
        event["preferred"] = any(event is other for other in kept)
    return events + [event | {"preferred": False} for event in withdrawn]


def distinct(events):
    """One report of each flare, from the lower numbered GOES when both saw it.

    An event number may hold several peaks, so the number alone does not match two
    reports.
    """
    kept = []
    for event in sorted(events, key=lambda e: (e["platform"], e["peak"])):
        if not any(_same(event, other) for other in kept):
            kept.append(event)
    return kept


def _same(event, other):
    if event["platform"] == other["platform"]:
        return False
    apart = abs(event["peak"] - other["peak"])
    numbered = event["event"] and event["event"] == other["event"]
    if event["region"] != other["region"]:
        # Now and then the two reports of one peak name different regions.
        return numbered and not apart
    if numbered:
        return apart <= timedelta(minutes=2)
    places = [(e["hg_lat"], e["hg_lon"]) for e in (event, other) if _is_own(e)]
    return not apart and len(places) == 2 and places[0] == places[1]


def _is_own(event):
    return event["position_source"] == "event"


def predictions(text):
    """Whole-disk flare and proton chances for three days."""
    lines = text.splitlines()
    header = next(line for line in lines if line.startswith(":Prediction_dates:"))
    labels = re.findall(r"\d{4}\s+[A-Z][a-z]{2}\s+\d{1,2}", header)
    days = [
        {
            "time": issued(text),
            "platform": SWPC,
            "product": "3-day predictions",
            "day": datetime.strptime(label, "%Y %b %d").replace(tzinfo=UTC),
        }
        for label in labels
    ]
    if len(days) != 3:
        raise ValueError("the predictions do not name three dates")
    for label, name in (
        ("Class_M", "class_m"),
        ("Class_X", "class_x"),
        ("Proton", "proton"),
    ):
        values = next(line for line in lines if line.startswith(label)).split()[1:]
        for day, value in zip(days, values, strict=True):
            if not 0 <= int(value) <= 100:
                raise ValueError(f"{label} has the probability {value}")
            day[name] = int(value)
    return days


def outlook(text):
    """Keep the three-hour bins and the daily peaks from the same issue."""
    lines = text.splitlines()
    first = next(i for i, line in enumerate(lines) if line.startswith("00-03UT"))
    labels = re.findall(r"[A-Z][a-z]{2}\s+\d{1,2}", lines[first - 1])
    if len(labels) != 3:
        raise ValueError("the Kp table does not name three dates")
    time = issued(text)
    midnight = time.replace(hour=0, minute=0)
    # The table has no years, which matters around New Year.
    near = {f"{d:%b} {d.day}": d for d in (midnight + i * DAY for i in range(-1, 5))}
    table = []
    for i, line in enumerate(lines[first : first + 8]):
        block, *values = re.sub(r"\(G\d\)", "", line).split()
        if block != f"{i * 3:02d}-{(i + 1) * 3 % 24:02d}UT" or len(values) != 3:
            raise ValueError(f"the Kp table has an unexpected row: {line.strip()}")
        table.append([float(value) for value in values])
    if len(table) != 8:
        raise ValueError("expected eight three-hour Kp intervals")
    if not all(0 <= value <= 9 for row in table for value in row):
        raise ValueError("a Kp value is outside 0 to 9")
    issue = {"time": time, "platform": SWPC}
    days, intervals = [], []
    for label, values in zip(labels, zip(*table), strict=True):
        day = near[" ".join(label.split())]
        days.append(dict(issue, product="3-day forecast", day=day, kp=max(values)))
        intervals.extend(
            dict(issue, valid=day + timedelta(hours=3 * i), kp=kp)
            for i, kp in enumerate(values)
        )
    return days, intervals


def issued(text):
    line = next(line for line in text.splitlines() if line.startswith(":Issued:"))
    return datetime.strptime(line, ":Issued: %Y %b %d %H%M UTC").replace(tzinfo=UTC)


def stamp(text):
    return datetime.fromisoformat(text).replace(tzinfo=UTC)
