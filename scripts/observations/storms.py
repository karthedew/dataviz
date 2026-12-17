# /// script
# requires-python = ">=3.12"
# dependencies = ["netCDF4==1.7.5.1.post1"]
# ///
"""Rebuild the fixed, one-hour GOES-19 GLM case study."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import sleep
from urllib.error import URLError
from xml.etree import ElementTree

from common import fetch, sample
from lightning import GLM_BUCKET, _flashes

START = datetime(2026, 12, 15, 7, tzinfo=UTC)
END = START + timedelta(hours=1)
OUTPUT = Path(__file__).resolve().parents[2] / "data" / "storms.json"

# Non-overlapping geographic windows selected from the weekly sample.
HALF_WIDTH = 0.7
REGIONS = [
    ("cochabamba", "Cochabamba, Bolivia", -17.3, -65.1),
    ("chaco", "Gran Chaco, Paraguay", -21.4, -60.1),
    ("parana", "Paraná, Brazil", -24.9, -50.7),
    ("amazonas", "Amazonas, Brazil", -8.1, -61.7),
]


def _download(url):
    for attempt in range(3):
        try:
            return fetch(url)
        except (URLError, TimeoutError) as error:
            if attempt == 2:
                raise ConnectionError(f"Could not fetch {url}") from error
            sleep(2**attempt)


def _products():
    # Include the next product for flashes whose first event precedes its start.
    files = {}
    for hour in (START, END):
        prefix = f"GLM-L2-LCFA/{hour:%Y/%j/%H}/"
        url = f"{GLM_BUCKET}?list-type=2&prefix={prefix}"
        listing = ElementTree.fromstring(_download(url))
        for item in listing.findall(".//{*}Key"):
            key = item.text
            stamp = key.split("_s")[1].split("_")[0]
            time = datetime.strptime(stamp, "%Y%j%H%M%S%f").replace(tzinfo=UTC)
            if START <= time <= END:
                files[time] = GLM_BUCKET + key
    for second in range(0, 3601, 20):
        time = START + timedelta(seconds=second)
        if time not in files:
            raise ValueError(f"Missing GOES-19 GLM product at {time}")
        yield files[time]


def _region(row):
    for slug, _, lat, lon in REGIONS:
        if abs(row["lat"] - lat) <= HALF_WIDTH and abs(row["lon"] - lon) <= HALF_WIDTH:
            return slug
    return None


def storms():
    rows = []
    urls = list(_products())
    # Only the HTTP requests run concurrently. Decode NetCDF in one thread.
    with ThreadPoolExecutor(max_workers=5) as pool:
        for index, payload in enumerate(pool.map(_download, urls), 1):
            for row in _flashes(payload, START, END):
                if slug := _region(row):
                    rows.append({**row, "storm": slug})
            if index % 30 == 0:
                print(f"Read {index}/{len(urls)} products", flush=True)
    result = sample(
        "Lightning storms",
        "NOAA GOES-19",
        "https://registry.opendata.aws/noaa-goes/",
        "GOES-19 GLM flash centroids in fixed study windows. Each point marks "
        "a good-quality flash by first-event time and radiant energy at the sensor.",
        "Flash radiant energy",
        "fJ",
        rows,
    )
    result["storms"] = [
        {
            "id": slug,
            "title": title,
            "center": [lat, lon],
            "start": START.isoformat().replace("+00:00", "Z"),
            "end": END.isoformat().replace("+00:00", "Z"),
        }
        for slug, title, lat, lon in REGIONS
    ]
    return result


if __name__ == "__main__":
    data = storms()
    for slug, title, *_ in REGIONS:
        count = sum(row["storm"] == slug for row in data["records"])
        if not count:
            raise ValueError(f"No flashes in {title}")
        print(f"{title} — {count:,} flashes")
    OUTPUT.write_text(
        json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
        encoding="utf-8",
    )
