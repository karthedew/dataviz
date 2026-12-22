"""Scientific field vocabulary shared by declarations and array validation.

This module uses only Python values, so configuration can load without array or
storage libraries. Runtime validation belongs to ``contract``.
"""

CONVENTIONS = "CF-1.11"
# Appending to a group stored in minutes silently rounds finer timestamps, so
# every time is an integer count of microseconds from one fixed epoch.
EPOCH_UNITS = "microseconds since 1970-01-01"
CALENDAR = "proleptic_gregorian"
# A missing time. In `end` it means the event is still open. Reads back as NaT.
OPEN = -(2**63)
EPOCH_FORMATS = {"s": 1e6, "ms": 1e3, "us": 1.0}

FRAMES = {
    # Positions on or above Earth. Elevation is NaN when the source has none.
    "earth": ("lat", "lon", "elevation"),
    # Heliographic positions can never reach an Earth map by accident.
    "sun": ("hg_lat", "hg_lon"),
    # In-situ measurements without a map position, such as the L1 solar wind.
    "space": (),
}
GRID_AXES = {"earth": ("lat", "lon"), "sun": ("hpy", "hpx")}
DATUMS = ("WGS84", "mean_sea_level", "unspecified")

TIME_ENCODING = {"units": EPOCH_UNITS, "calendar": CALENDAR}
FIXED = {
    "time": {**TIME_ENCODING, "standard_name": "time", "axis": "T"},
    "end": {**TIME_ENCODING, "long_name": "End"},
    "lat": {"standard_name": "latitude", "units": "degrees_north", "axis": "Y"},
    "lon": {"standard_name": "longitude", "units": "degrees_east", "axis": "X"},
    "elevation": {"units": "m", "positive": "up", "axis": "Z"},
    "hg_lat": {"long_name": "Heliographic latitude", "units": "degrees"},
    "hg_lon": {
        "long_name": "Heliographic longitude",
        "units": "degrees",
        "positive": "west",
    },
    "hpy": {"standard_name": "projection_y_coordinate", "units": "arcsec", "axis": "Y"},
    "hpx": {"standard_name": "projection_x_coordinate", "units": "arcsec", "axis": "X"},
}
