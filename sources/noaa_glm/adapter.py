# /// script
# requires-python = ">=3.14"
# dependencies = ["netCDF4==1.7.5.1.post1"]
# ///
"""Read every flash of a GLM file and the number of flashes the file reports."""

import numpy as np
from netCDF4 import Dataset


def decode(path, meta):
    with Dataset(path) as data:
        size = data.dimensions["number_of_flashes"].size
        # A file without lightning has the fill value here, not zero.
        count = int(np.ma.filled(data["flash_count"][:], 0))
        if count != size:
            raise ValueError(f"the file reports {count} flashes and holds {size}")
        first = data["flash_time_offset_of_first_event"]
        last = data["flash_time_offset_of_last_event"]
        lon = data["flash_lon"][:].astype("float64")
        flashes = {
            "time": _moments(first),
            "lat": data["flash_lat"][:].astype("float64"),
            "lon": np.where(lon >= 180, lon - 360, lon),
            "flash": data["flash_id"][:],
            "energy": data["flash_energy"][:].astype("float64"),
            "area": data["flash_area"][:].astype("float64"),
            "duration": last[:].astype("float64") - first[:],
            "quality": data["flash_quality_flag"][:],
        }
    return {"flashes": flashes, "granules": {"flashes": np.array([count])}}


def _moments(offset):
    """A flash can begin a few seconds before its file does."""
    start = np.datetime64(offset.units.removeprefix("seconds since ").strip(), "us")
    micros = np.round(offset[:].astype("float64") * 1e6)
    return start + micros.astype("timedelta64[us]")
