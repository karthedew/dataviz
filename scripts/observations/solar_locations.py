# /// script
# requires-python = ">=3.12"
# dependencies = ["netCDF4==1.7.5.1.post1"]
# ///
"""Enrich staged GOES-19 XRS flare summaries before historical publication."""

import argparse
import json
import math
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError

if __package__:
    from .common import fetch
    from .solar_events import DAY, coordinates, iso, stamp
else:
    from common import fetch
    from solar_events import DAY, coordinates, iso, stamp

LOCATIONS = (
    "https://data.ngdc.noaa.gov/platforms/solar-space-observing-satellites/"
    "goes/goes19/l2/data/xrsf-l2-flloc_science/"
)
REPORTS = "https://www.ngdc.noaa.gov/stp/space-weather/swpc-products/daily_reports/"
SOURCES = [
    {"name": "NOAA NCEI GOES-19 XRS flare locations", "url": LOCATIONS},
    {"name": "NOAA SWPC edited events", "url": REPORTS + "solar_event_reports/"},
    {"name": "NOAA SWPC solar regions", "url": REPORTS + "solar_region_summaries/"},
]


def positions(payload):
    from netCDF4 import Dataset, num2date

    with Dataset("locations.nc", memory=payload) as dataset:
        times = num2date(
            dataset["time"][:],
            dataset["time"].units,
            only_use_cftime_datetimes=False,
        )
        # NOAA supplies Stonyhurst longitude first, increasing toward solar west.
        # Preserve masked coordinates (including limb events) as missing.
        pairs = dataset["flloc_hg"][:].filled(float("nan"))
        for fid, peak, (lon, lat) in zip(
            dataset["flare_id"][:], times, pairs, strict=True
        ):
            if not (
                math.isfinite(lat)
                and math.isfinite(lon)
                and abs(lat) <= 90
                and abs(lon) <= 90
            ):
                continue
            code = f"{'N' if lat >= 0 else 'S'}{abs(lat):02.0f}{'W' if lon >= 0 else 'E'}{abs(lon):02.0f}"
            yield (str(fid), peak.replace(tzinfo=UTC)), (float(lon), float(lat), code)


def regions(text, day):
    # Section I: spotted regions at 24:00 on the day before the SRS issue.
    for line in text.splitlines():
        if line.startswith(("IA.", "II.")):
            break
        fields = line.split()
        if len(fields) < 8 or not fields[0].isdigit():
            continue
        if point := coordinates(fields[1]):
            yield {
                "id": fields[0],
                "time": iso(day),
                **point,
                "area": int(fields[3]),
                "classification": fields[4],
                "spots": int(fields[6]),
                "magnetic": fields[7],
            }


def assignments(text, day):
    for line in text.splitlines():
        # Fixed-width SWPC reports. Require both times and an explicit region.
        if line[43:46] != "XRA" or not line[76:80].strip().isdigit():
            continue
        begin, peak = line[11:15], line[18:22]
        if not (begin.isdigit() and peak.isdigit()):
            continue
        start = day.replace(hour=int(begin[:2]), minute=int(begin[2:]))
        maximum = day.replace(hour=int(peak[:2]), minute=int(peak[2:]))
        if maximum < start:
            maximum += DAY
        yield (start, maximum), line[76:80].strip()


def enrich(doc, locations, reports, links):
    start, end = stamp(doc["start"]), stamp(doc["end"])
    known = {
        (r["id"], r["time"]): r for r in reports if start <= stamp(r["time"]) <= end
    }
    known.update({(r["id"], r["time"]): r for r in doc["regions"]})
    doc["regions"] = list(known.values())
    for event in doc["events"]:
        if event["observatory"] != "GOES-19" or event["position_source"]:
            continue
        peak = stamp(event["peak"])
        candidates = locations.get((event["id"], peak), set())
        if len(candidates) == 1:
            lon, lat, code = next(iter(candidates))
            event.update(position_source="event", lat=lat, lon=lon, location=code)
        ids = links.get((stamp(event["start"]), peak), set())
        if len(ids) != 1:
            continue
        region = next(iter(ids))
        matches = [r for r in doc["regions"] if r["id"] == region]
        if not matches:
            continue
        report = min(matches, key=lambda r: abs(stamp(r["time"]) - peak))
        if abs(stamp(report["time"]) - peak) > DAY:
            continue
        event.update(region=region, region_time=report["time"])
        if not event["position_source"]:
            event.update(
                position_source="region",
                **{k: report[k] for k in ("location", "lat", "lon")},
            )
    doc["sources"].extend(s for s in SOURCES if s not in doc["sources"])
    doc["description"] = (
        "GOES-19 XRS flares. Solid dots use NOAA science locations matched by flare ID and peak. "
        "Rings use a reported region center within 24 h of a matching SWPC event. "
        "Flares without a reliable location remain in the catalog. "
        "Planetary Kp: GFZ Potsdam (Matzka et al., 2021, doi:10.5880/Kp.0001, CC BY 4.0)."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    docs = [json.loads(path.read_bytes()) for path in args.files]
    days = sorted({stamp(e["peak"]).date() for d in docs for e in d["events"]})
    dates = sorted({stamp(d["start"]) + i * DAY for d in docs for i in range(8)})
    urls = []
    for month in sorted({d.strftime("%Y/%m/") for d in days}):
        listing = fetch(LOCATIONS + month).decode()
        for name, day in re.findall(
            r'href="(sci_xrsf-l2-flloc_g19_d(\d{8})_v[\d-]+\.nc)"', listing
        ):
            if datetime.strptime(day, "%Y%m%d").date() in days:
                urls.append(("locations", None, LOCATIONS + month + name))
    for d in dates:
        urls.append(
            ("regions", d, REPORTS + f"solar_region_summaries/{d:%Y/%m/%Y%m%d}SRS.txt")
        )
        urls.append(
            ("events", d, REPORTS + f"solar_event_reports/{d:%Y/%m/%Y%m%d}events.txt")
        )

    def download(item):
        kind, day, url = item
        path = args.cache / url.split("/")[-1]
        if not path.exists():
            try:
                path.write_bytes(fetch(url))
            except HTTPError as exc:
                if exc.code != 404:
                    raise
                print("Unavailable:", url)
                return kind, day, None
        return kind, day, path.read_bytes()

    locations, links, reports = defaultdict(set), defaultdict(set), []
    with ThreadPoolExecutor(3) as pool:
        for kind, day, payload in pool.map(download, urls):
            if not payload:
                continue
            if kind == "locations":
                for key, position in positions(payload):
                    locations[key].add(position)
            elif kind == "regions":
                reports.extend(regions(payload.decode(), day))
            else:
                for key, region in assignments(payload.decode(), day):
                    links[key].add(region)
    for doc in docs:
        enrich(doc, locations, reports, links)
        output = args.output / doc["end"][:10] / "solar_events.json"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(doc, allow_nan=False, ensure_ascii=False))
        print(
            doc["end"],
            sum(bool(e["position_source"]) for e in doc["events"]),
            "of",
            len(doc["events"]),
        )


if __name__ == "__main__":
    main()
