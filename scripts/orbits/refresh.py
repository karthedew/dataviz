# /// script
# requires-python = ">=3.12"
# dependencies = ["skyfield==1.55", "sgp4==2.27", "numpy==2.5.5"]
# ///
"""Produce an offline, seven-day satellite replay from public GP elements."""

import argparse
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.request import Request, urlopen

from skyfield.api import EarthSatellite, load, wgs84

HERE = Path(__file__).resolve().parent
OUTPUT = HERE.parents[1] / "data" / "orbits.json"
# The collector has a separate PEP 723 environment. The compiler is stdlib-only.
sys.path.insert(0, str(HERE.parents[1] / "src"))
from constellation_insights.config.registry import REGISTRY, load_registry

BASE = "https://celestrak.org/NORAD/elements/"
STEP_SECONDS = 180
WINDOW = timedelta(days=7)


def download(registry):
    """Fetch each query once. Match only IDs assigned to that query."""
    feeds = {}
    for key, sat in registry.items():
        feeds.setdefault(sat["feed"], set()).add(key)
    elements = {}
    for query, members in feeds.items():
        url = f"{BASE}gp.php?{query}&FORMAT=json"
        request = Request(url, headers={"User-Agent": "orbital-notebooks/0.1"})
        with urlopen(request, timeout=45) as response:
            for row in json.load(response):
                key = str(row["NORAD_CAT_ID"])
                if key in members and (
                    key not in elements or row["EPOCH"] > elements[key][1]["EPOCH"]
                ):
                    elements[key] = (url, row)
    return elements


def build_replay(start, elements, registry):
    ts = load.timescale(builtin=True)
    step = timedelta(seconds=STEP_SECONDS)
    times = ts.from_datetimes([start + i * step for i in range(WINDOW // step + 1)])
    satellites = []
    for key, entry in registry.items():
        name = entry["name"]
        if key not in elements:
            raise ValueError(f"No elements for {name} ({key}). Check {entry['feed']}.")
        url, row = elements[key]
        if str(row["NORAD_CAT_ID"]) != key:
            raise ValueError(f"Mismatched orbit elements for {name}")
        epoch = datetime.fromisoformat(row["EPOCH"]).replace(tzinfo=UTC)
        if max(abs(start - epoch), abs(start + WINDOW - epoch)) > timedelta(days=10):
            raise ValueError(f"{name} elements too far from replay window ({epoch})")
        track = EarthSatellite.from_omm(ts, row).at(times)
        if any(track.message):
            error = next(message for message in track.message if message)
            raise ValueError(f"{name} SGP4 propagation failed: {error}")
        point = wgs84.geographic_position_of(track)
        satellites.append(
            {
                **entry,
                "source_url": url,
                "epoch": epoch.isoformat().replace("+00:00", "Z"),
                "elements": row,
                "positions": [
                    [round(lon, 3), round(lat, 3), round(alt, 1)]
                    for lon, lat, alt in zip(
                        point.longitude.degrees,
                        point.latitude.degrees,
                        point.elevation.km,
                        strict=True,
                    )
                ],
            }
        )
    return {
        "start": start.isoformat().replace("+00:00", "Z"),
        "step_seconds": STEP_SECONDS,
        "source_url": BASE,
        "description": (
            "SGP4 estimates from CelesTrak orbital elements, sampled every three minutes. "
            "Positions are modeled and can drift from measured tracks."
        ),
        "satellites": satellites,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--rebuild", action="store_true", help="Reuse archived inputs and dates"
    )
    parser.add_argument(
        "--end",
        type=datetime.fromisoformat,
        help="Override the UTC cutoff, e.g. 2026-12-16T04:00:00Z",
    )
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--registry", type=Path, default=REGISTRY)
    args = parser.parse_args()
    registry = load_registry(args.registry)
    if args.rebuild:
        archive = json.loads(OUTPUT.read_text())
        start = datetime.fromisoformat(archive["start"])
        elements = {
            s["id"]: (s["source_url"], s["elements"]) for s in archive["satellites"]
        }
        # The archive may be older than a satellite's entry.
        registry = {key: sat for key, sat in registry.items() if key in elements}
    else:
        start = datetime.now(UTC).replace(minute=0, second=0, microsecond=0) - WINDOW
        elements = download(registry)
    if args.end is not None:
        if args.end.tzinfo is None or any(
            (args.end.minute, args.end.second, args.end.microsecond)
        ):
            parser.error("--end must be an offset-aware whole hour")
        start = args.end.astimezone(UTC) - WINDOW
    replay = build_replay(start, elements, registry)
    encoded = json.dumps(replay, separators=(",", ":"), allow_nan=False)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temp = args.output.with_suffix(".json.tmp")
    temp.write_text(encoded + "\n")
    temp.replace(args.output)
    print(f"Wrote {len(replay['satellites'])} tracks from {start} to {start + WINDOW}")


if __name__ == "__main__":
    main()
