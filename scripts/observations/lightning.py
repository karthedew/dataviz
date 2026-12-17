"""Sample a week of NOAA GOES-East GLM flash products."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from xml.etree import ElementTree

from common import fetch, record, sample
from netCDF4 import Dataset

GLM_BUCKET = "https://noaa-goes19.s3.amazonaws.com/"
MAX_FLASHES = 110


def _granule(when):
    prefix = f"GLM-L2-LCFA/{when:%Y/%j/%H}/OR_GLM-L2-LCFA_G19_s{when:%Y%j%H%M%S}"
    listing = ElementTree.fromstring(fetch(f"{GLM_BUCKET}?list-type=2&prefix={prefix}"))
    key = listing.findtext(".//{*}Key")
    return fetch(GLM_BUCKET + key) if key else None


def _flashes(payload, start, end):
    # netCDF4 unpacks the unsigned fields, applying each scale and offset.
    with Dataset("glm.nc", memory=payload) as data:
        offset = data["flash_time_offset_of_first_event"]
        epoch = datetime.fromisoformat(
            offset.units.removeprefix("seconds since ")
        ).replace(tzinfo=UTC)
        columns = (
            offset[:],
            data["flash_quality_flag"][:],
            data["flash_lat"][:],
            data["flash_lon"][:],
            data["flash_energy"][:],
            data["flash_id"][:],
        )
        for seconds, flag, lat, lon, energy, number in zip(*columns, strict=True):
            if not (
                flag == 0 and energy > 0 and -90 <= lat <= 90 and -180 <= lon <= 180
            ):
                continue
            # A flash's first event can occur just before its granule starts.
            time = epoch + timedelta(seconds=float(seconds))
            if start <= time < end:
                yield record(
                    time,
                    round(float(energy) * 1e15, 3),
                    f"GOES-19 GLM · {number}",
                    round(float(lat), 5),
                    round(float(lon), 5),
                    platform="GOES-19",
                )


def lightning(end):
    start = end - timedelta(days=7)
    times = [start + timedelta(hours=h) for h in range(0, 168, 3)]
    times.append(end - timedelta(minutes=10))  # Allow for publication latency.
    rows = []
    # Only parallelize HTTP. The NetCDF reader is not thread safe.
    with ThreadPoolExecutor(max_workers=4) as pool:
        for payload in pool.map(_granule, times):
            if payload is None:
                continue
            flashes = list(_flashes(payload, start, end))
            count = min(len(flashes), MAX_FLASHES)
            rows.extend(flashes[i * len(flashes) // count] for i in range(count))
    return sample(
        "Lightning",
        "NOAA GOES-19",
        "https://registry.opendata.aws/noaa-goes/",
        "GLM flash centroids from 20-second products every three hours, plus a "
        "sample ten minutes before cutoff, where available. Up to "
        f"{MAX_FLASHES} good-quality flashes per product, evenly spaced by record "
        "index. Energy is measured at the sensor.",
        "Flash radiant energy",
        "fJ",
        rows,
    )
