# /// script
# requires-python = ">=3.14"
# dependencies = ["netCDF4==1.7.5.1.post1"]
# ///
"""Read the engineering values that travel inside public GOES-R Level 1b files.

Each file gives one reading per field, the first valid one, at the time the file
starts. Units and the meaning of flags are those written in the file.
"""

import numpy as np
from netCDF4 import Dataset

SOLAR = "Solar array current, channels"
DARK = "IntegratedSignalsEUVSC_DarkMask"
# (field, place in the last axis, instrument, metric, kind). A field without an
# instrument describes the whole spacecraft, whichever instrument's file carries it.
FIELDS = {
    "EXIS-L1b-SFXR": [
        ("solar_array_current", 0, "", f"{SOLAR} 1-4", "health"),
        ("solar_array_current", 1, "", f"{SOLAR} 5-8", "health"),
        ("solar_array_current", 2, "", f"{SOLAR} 9-12", "health"),
        ("solar_array_current", 3, "", f"{SOLAR} 13-16", "health"),
        ("SC_eclipse_flag", None, "", "Eclipse state", "health"),
        ("yaw_flip_flag", None, "", "Yaw flip state", "health"),
        (
            "asic1_temperature",
            None,
            "EXIS",
            "XRS circuit board 1 temperature",
            "health",
        ),
        (
            "asic2_temperature",
            None,
            "EXIS",
            "XRS circuit board 2 temperature",
            "health",
        ),
        ("sps_temperature", 0, "EXIS", "Sun position sensor temperature", "health"),
        ("xrs_mode", None, "EXIS", "XRS operating mode", "health"),
        ("xrs_runctrlmd", None, "EXIS", "XRS run control mode", "calibration"),
        ("integration_time", None, "EXIS", "XRS integration time", "calibration"),
        ("exis_configuration_id", None, "EXIS", "Configuration number", "calibration"),
    ],
    "EXIS-L1b-SFEU": [
        ("euvsaAvgTemp", None, "EXIS", "EUVS-A detector temperature", "health"),
        ("euvsbAvgTemp", None, "EXIS", "EUVS-B detector temperature", "health"),
        ("euvsc1AvgTemp", None, "EXIS", "EUVS-C detector 1 temperature", "health"),
        ("euvsc2AvgTemp", None, "EXIS", "EUVS-C detector 2 temperature", "health"),
        (DARK, 0, "EXIS", "EUVS-C dark signal", "calibration"),
    ],
    "SEIS-L1b-SGPS": [
        (name, (unit, place), "SEISS", f"{label} {metric}", "health")
        for unit, label in enumerate(("SGPS-X", "SGPS+X"))
        for name, place, metric in (
            ("sgps_sensor_temperature", 0, "telescope 3 temperature"),
            ("sgps_sensor_temperature", 1, "voltage regulator temperature"),
            ("sgps_sensor_temperature", 2, "baseplate temperature"),
            ("sgps_sensor_temperature", 3, "telescope 2 temperature"),
            ("Instrument_Mode", None, "operating mode"),
        )
    ],
    "ABI-L1b-RadM-C01": [
        ("kappa0", None, "ABI", "Reflectance factor kappa, band 1", "calibration"),
        ("b_h_NRTH", 0, "ABI", "GSICS harmonization slope, band 1", "calibration"),
    ],
    "ABI-L1b-RadM-C13": [
        (
            "maximum_focal_plane_temperature",
            None,
            "ABI",
            "Focal plane temperature, band 13 maximum",
            "health",
        ),
        ("planck_fk1", None, "ABI", "Planck coefficient fk1, band 13", "calibration"),
        ("planck_fk2", None, "ABI", "Planck coefficient fk2, band 13", "calibration"),
        ("planck_bc1", None, "ABI", "Band correction offset, band 13", "calibration"),
        ("planck_bc2", None, "ABI", "Band correction scale, band 13", "calibration"),
        ("a_h_NRTH", 0, "ABI", "GSICS harmonization offset, band 13", "calibration"),
        ("b_h_NRTH", 0, "ABI", "GSICS harmonization slope, band 13", "calibration"),
    ],
    "SUVI-L1b-Fe195": [
        ("CCD_TMP1", None, "SUVI", "Camera temperature, sensor 1", "health"),
        ("CCD_TMP2", None, "SUVI", "Camera temperature, sensor 2", "health"),
        ("CCD_BIAS", None, "SUVI", "Camera bias level", "calibration"),
    ],
}
# SUVI images are FITS, whose header names no units. The NetCDF copy of the same image
# holds the same numbers and gives these.
FITS_UNITS = {"CCD_TMP1": "degrees_C", "CCD_TMP2": "degrees_C", "CCD_BIAS": "counts"}
# Anything outside is a unit mistake or a broken sensor, not a temperature on board.
TEMPERATURES = {"K": (40, 400), "degrees_C": (-150, 125)}


def decode(path, meta):
    product = meta["set"]["product"]
    read = _fits if product.startswith("SUVI") else _netcdf
    rows = [
        (instrument, metric, value, unit, kind, name, meaning)
        for (name, _, instrument, metric, kind), (value, unit, meaning) in read(
            path, FIELDS[product]
        )
        if np.isfinite(value) and _plausible(metric, value, unit)
    ]
    names = ("instrument", "metric", "value", "unit", "kind", "register", "meaning")
    table = dict(zip(names, map(list, zip(*rows)))) if rows else {n: [] for n in names}
    start = np.datetime64(meta["start"].replace(tzinfo=None), "us")
    return {
        "readings": {"time": np.full(len(rows), start), **table},
        "files": {"readings": np.array([len(rows)])},
    }


def _netcdf(path, fields):
    with Dataset(path) as data:
        for field in fields:
            variable = data[field[0]]
            meaning = ""
            value = _first(variable[...], field[1])
            if hasattr(variable, "flag_meanings") and np.isfinite(value):
                words = variable.flag_meanings.split()
                codes = np.atleast_1d(variable.flag_values).tolist()
                meaning = dict(zip(codes, words)).get(int(value), "").replace("_", " ")
            unit = {"count": "counts", "seconds": "s"}.get(variable.units)
            yield field, (value, unit or variable.units, meaning)


def _first(values, place):
    """The first valid sample. Fill values come masked and become NaN."""
    values = np.ma.filled(np.ma.asarray(values, dtype="float64"), np.nan)
    match place:
        case (unit, None):  # samples, then the two sensor units
            values = values[:, unit]
        case (unit, part):
            values = values[:, unit, part]
        case int():
            values = values[..., place]
    values = np.ravel(values)
    valid = values[np.isfinite(values)]
    return float(valid[0]) if len(valid) else np.nan


def _fits(path, fields):
    """The primary header is plain text in cards of 80 characters."""
    cards = {}
    with path.open("rb") as file:
        if not file.peek(6).startswith(b"SIMPLE"):
            raise ValueError("the file is not a FITS image")
        for card in iter(lambda: file.read(80).decode("ascii").rstrip(), "END"):
            if not card and not file.peek(1):
                raise ValueError("the FITS header has no end")
            if card[8:10] == "= ":
                cards[card[:8].strip()] = card[10:].partition("/")[0].strip()
    for field in fields:
        name = field[0]
        value = float(cards[name].replace("D", "E"))
        yield field, (np.nan if value <= -999 else value, FITS_UNITS[name], "")


def _plausible(metric, value, unit):
    if "temperature" not in metric:
        return True
    low, high = TEMPERATURES[unit]
    if not low < value < high:
        raise ValueError(f"{metric} is {value:g} {unit}, which cannot be right")
    return True
