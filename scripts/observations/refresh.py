# /// script
# requires-python = ">=3.12"
# dependencies = ["netCDF4==1.7.5.1.post1"]
# ///
"""Refresh bounded, offline notebook examples from public science feeds."""

import argparse
import csv
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from common import fetch, record, sample
from earthquake import earthquake
from fire import FIRMS, fire
from lightning import lightning
from weather import weather

DATA = Path(__file__).resolve().parents[2] / "data"
XRAYS = "https://services.swpc.noaa.gov/json/goes/primary/xrays-7-day.json"
IU = "https://service.earthscope.org/fdsnws/station/1/query?net=IU&level=station&format=text"


def space_weather(end):
    peaks = {}
    for row in json.loads(fetch(XRAYS)):
        if row["energy"] != "0.1-0.8nm" or not row["flux"] or row["flux"] < 0:
            continue
        time = datetime.fromisoformat(row["time_tag"])
        if end - timedelta(days=7) <= time < end:
            bucket = int(time.timestamp()) // 900
            value = round(row["flux"] * 1e6, 5)
            if bucket not in peaks or value > peaks[bucket]["value"]:
                satellite = f"GOES-{row['satellite']}"
                peaks[bucket] = record(
                    time, value, f"{satellite} XRS", platform=satellite
                )
    return sample(
        "Space weather",
        "NOAA SWPC",
        XRAYS,
        "GOES solar X-ray flux in the 0.1–0.8 nm band. Each point marks the "
        "highest one-minute reading in a 15-minute interval.",
        "Solar X-ray flux",
        "µW/m²",
        peaks.values(),
    )


def stations(end):
    date = end.date().isoformat()
    url = f"{IU}&startbefore={date}&endafter={date}"
    lines = fetch(url).decode().splitlines()
    sites = []
    for network, code, lat, lon, _, name, _, _ in csv.reader(lines[1:], delimiter="|"):
        sites.append(
            {
                "id": f"{network}.{code}",
                "name": name,
                "lat": float(lat),
                "lon": float(lon),
            }
        )
    if not sites:
        raise ValueError("Empty EarthScope station inventory")
    return {
        "source_url": url,
        "description": f"Global Seismograph Network (IRIS/USGS). IU sites listed by EarthScope on {date}.",
        "stations": sites,
    }


FEEDS = {
    fn.__name__: fn
    for fn in (weather, lightning, fire, earthquake, space_weather, stations)
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="+", choices=FEEDS, default=list(FEEDS))
    parser.add_argument(
        "--end",
        type=datetime.fromisoformat,
        help="Override the UTC cutoff, e.g. 2026-12-16T04:00:00Z",
    )
    parser.add_argument("--output", type=Path, default=DATA)
    parser.add_argument(
        "--save-firms",
        type=Path,
        help="Share this download with the regional collector",
    )
    args = parser.parse_args()
    end = args.end or datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    if end.tzinfo is None or any((end.minute, end.second, end.microsecond)):
        parser.error("--end must be an offset-aware whole hour")
    end = end.astimezone(UTC)
    print(f"Sampling through {end.isoformat()}", flush=True)
    # Decode and serialize every requested feed before replacing offline samples.
    snapshots = {}
    for name in args.only:
        if name == "fire" and args.save_firms:
            payload = fetch(FIRMS)
            data = fire(end, payload)
            args.save_firms.write_bytes(payload)
        else:
            data = FEEDS[name](end)
        folder = args.output if name == "stations" else args.output / "samples"
        rows = data["stations"] if name == "stations" else data["records"]
        snapshots[folder / f"{name}.json"] = json.dumps(
            data, ensure_ascii=False, allow_nan=False, indent=2
        )
        print(f"{name}: {len(rows)} rows", flush=True)
    for path, text in snapshots.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(text + "\n", encoding="utf-8")
        temporary.replace(path)


if __name__ == "__main__":
    main()
