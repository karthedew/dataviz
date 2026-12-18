# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Collect a week of preliminary SWPC flare reports and the issued solar outlook."""

import argparse
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

if __package__:
    from .common import fetch
else:
    from common import fetch

BASE = "https://services.swpc.noaa.gov/"
EVENTS = BASE + "json/edited_events.json"
REGIONS = BASE + "json/solar_regions.json"
PREDICTIONS = BASE + "text/3-day-solar-geomag-predictions.txt"
OUTLOOK = BASE + "text/3-day-forecast.txt"
SOURCES = [
    {"name": "NOAA SWPC edited events", "url": EVENTS},
    {"name": "NOAA SWPC solar regions", "url": REGIONS},
    {"name": "NOAA SWPC whole-disk predictions", "url": PREDICTIONS},
    {"name": "NOAA SWPC three-day outlook", "url": OUTLOOK},
]
OUTPUT = Path(__file__).resolve().parents[2] / "data/solar_events.json"
DAY = timedelta(days=1)


def stamp(value):
    dt = datetime.fromisoformat(value)
    return dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)


def iso(value):
    return value.isoformat().replace("+00:00", "Z")


def coordinates(code):
    """Read heliographic positions from the published N/S and E/W location codes."""
    m = re.fullmatch(r"([NS])(\d{2})([EW])(\d{2})", (code or "").strip())
    if not m or int(m[2]) > 90 or int(m[4]) > 90:
        return None
    return {
        "location": m[0],
        "lat": int(m[2]) * (1 if m[1] == "N" else -1),
        "lon": int(m[4]) * (1 if m[3] == "W" else -1),
    }


def region_reports(rows, start, end):
    """SRS positions are valid at 24 UTC on the observed date. Skip off-disk rows."""
    reports = []
    for row in rows:
        time = stamp(row["observed_date"]) + DAY
        position = coordinates(row["location"])
        if not position or not start <= time <= end:
            continue
        reports.append(
            {
                "id": str(row["region"]),
                "time": iso(time),
                **position,
                "area": row["area"],
                "spots": row["number_spots"],
                "magnetic": row["mag_class"],
                "classification": row["spot_class"],
            }
        )
    return sorted(reports, key=lambda r: (r["time"], r["id"]))


def _distinct_xra(rows):
    """Prefer one GOES report for a common peak. A bin may contain multiple peaks."""
    seen = []
    for row in sorted(rows, key=lambda r: (r["observatory"], r["max_datetime"])):
        peak = stamp(row["max_datetime"])
        if any(
            old["observatory"] != row["observatory"]
            and old.get("region") == row.get("region")
            and (
                (
                    row["bin"] is not None
                    and old["bin"] == row["bin"]
                    and abs(time - peak) <= timedelta(minutes=2)
                )
                or (
                    peak == time
                    and row.get("location")
                    and row["location"] == old.get("location")
                )
            )
            for time, old in seen
        ):
            continue
        seen.append((peak, row))
    return sorted(seen, key=lambda pair: pair[0])


def flare_events(rows, regions, start, end):
    optical = {}
    xrays = []
    for row in rows:
        if not row.get("max_datetime") or not start <= stamp(row["max_datetime"]) < end:
            continue
        if row["type"] == "XRA" and row["particulars1"]:
            xrays.append(row)
        if row["type"] == "FLA" and row["bin"] is not None and row["region"]:
            point = coordinates(row["location"])
            if point:
                key = row["bin"], row["max_datetime"], row["region"]
                optical.setdefault(key, []).append((row["quality"], point))
    events = []
    for peak, row in _distinct_xra(xrays):
        region = str(row["region"]) if row["region"] else None
        matches = (
            report
            for report in regions
            if report["id"] == region and abs(stamp(report["time"]) - peak) <= DAY
        )
        report = min(matches, key=lambda r: abs(stamp(r["time"]) - peak), default=None)
        point = coordinates(row["location"])
        source = "event" if point else None
        key = row["bin"], row["max_datetime"], row["region"]
        if not point and key in optical:
            _, point = max(optical[key], key=lambda item: item[0])
            source = "optical"
        if not point and report:
            point = coordinates(report["location"])
            source = "region"
        stop = stamp(row["end_datetime"]) if row["end_datetime"] else None
        events.append(
            {
                "id": f"{peak:%Y%m%dT%H%M%S}-{row['bin']}",
                "start": iso(stamp(row["begin_datetime"])),
                "peak": iso(peak),
                "end": iso(stop) if stop and stop <= end else None,
                "class": row["particulars1"].strip(),
                "observatory": row["observatory"],
                "region": region,
                "region_time": report["time"] if report else None,
                "position_source": source,
                **(point or {"location": None, "lat": None, "lon": None}),
                "source_url": EVENTS,
            }
        )
    return events


def _issued(text):
    line = next(line for line in text.splitlines() if line.startswith(":Issued:"))
    return datetime.strptime(line, ":Issued: %Y %b %d %H%M UTC").replace(tzinfo=UTC)


def _kp_table(text, issued):
    """Match columns by calendar date. Forecast issues need not cover the same days."""
    lines = text.splitlines()
    line = next(i for i, s in enumerate(lines) if s.startswith("00-03UT"))
    labels = re.findall(r"[A-Z][a-z]{2}\s+\d{1,2}", lines[line - 1])
    if len(labels) != 3:
        raise ValueError("Invalid NOAA Kp date header")
    days = {}
    # The Kp table omits years, including during New Year transitions.
    candidates = [issued.date() + i * DAY for i in range(-1, 5)]
    for label in labels:
        month, day = label.split()
        date = next(
            d for d in candidates if d.strftime("%b") == month and d.day == int(day)
        )
        days[date.isoformat()] = []
    for i in range(8):
        block, *values = re.sub(r"\(G\d\)", "", lines[line + i]).split()
        if block != f"{i * 3:02d}-{(i + 1) * 3 % 24:02d}UT":
            raise ValueError("Invalid NOAA Kp interval")
        for day, value in zip(days, values, strict=True):
            if not 0 <= float(value) <= 9:
                raise ValueError("Invalid NOAA Kp index")
            days[day].append(float(value))
    return days


def forecast(predictions, outlook):
    lines = predictions.splitlines()
    header = next(s for s in lines if s.startswith(":Prediction_dates:"))
    labels = re.findall(r"\d{4}\s+[A-Z][a-z]{2}\s+\d{1,2}", header)
    if len(labels) != 3:
        raise ValueError("Invalid NOAA prediction dates")
    issued = _issued(outlook)
    kp = _kp_table(outlook, issued)
    days = []
    for label in labels:
        date = datetime.strptime(label, "%Y %b %d").date().isoformat()
        days.append(
            {"date": date, "c": None, "kp": max(kp.get(date, []), default=None)}
        )
    for label, field in (("Class_M", "m"), ("Class_X", "x"), ("Proton", "proton")):
        values = next(s for s in lines if s.startswith(label)).split()[1:]
        for day, value in zip(days, values, strict=True):
            if not 0 <= int(value) <= 100:
                raise ValueError("Invalid NOAA probability")
            day[field] = int(value)
    return {
        "issued": iso(_issued(predictions)),
        "kp_issued": iso(issued),
        "kp_intervals": {
            f"{date}T{3 * i:02}:00:00Z": value
            for date, values in kp.items()
            for i, value in enumerate(values)
        },
        "days": days,
    }


def collect(end):
    start = end - 7 * DAY
    reports = json.loads(fetch(REGIONS))
    if not isinstance(reports, list):
        raise TypeError("Invalid SWPC solar region feed")
    regions = region_reports(reports, start, end)
    records = json.loads(fetch(EVENTS))
    if not records or not isinstance(records, list):
        raise ValueError("Missing SWPC event feed")
    events = flare_events(records, regions, start, end)
    return {
        "start": iso(start),
        "end": iso(end),
        "events": events,
        "regions": regions,
        "forecast": forecast(fetch(PREDICTIONS).decode(), fetch(OUTLOOK).decode()),
        "sources": SOURCES,
        "description": (
            "Preliminary SWPC X-ray events selected by peak time. Paired GOES reports "
            "prefer the lower satellite number. Coordinates are heliographic degrees, "
            "north and west positive. Locations use the X-ray report, then the optical "
            "report for the same event, peak and region, then the nearest daily center "
            "of the assigned NOAA region within 24 hours as a proxy. Region areas are "
            "in millionths of a solar hemisphere. Forecasts use separately issued "
            "whole-disk flare and proton probabilities in percent and the daily "
            "maximum of the three-hour Kp table."
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--end", type=datetime.fromisoformat)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    end = args.end or datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    if end.tzinfo is None or any((end.minute, end.second, end.microsecond)):
        parser.error("Use an offset-aware whole hour for --end")
    doc = collect(end.astimezone(UTC))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.output.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, indent=2, allow_nan=False) + "\n")
    tmp.replace(args.output)
    print(
        f"{len(doc['events'])} X-ray flares and {len(doc['regions'])} region reports through {doc['end']}"
    )


if __name__ == "__main__":
    main()
