"""The shared Huron and Polaris tree for this workstation's science deployment."""

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REALM = "datalake"
ORGANIZATION = "constellation-insights"
CATALOG = "earth-observations"
BUCKET = ORGANIZATION
BASE = f"s3://{BUCKET}/{CATALOG}/"
OPERATIONS = ("constellation_runs", "constellation_state")

# A registration is an entire Icechunk history. Multiple spacecraft in one
# feed retain one registration, with per-spacecraft selectors in Huron.
_SOURCES = {
    "celestrak_gp": "celestrak.orbits",
    "earthscope_iu": "earthscope.iu",
    "iem_metar": "iem.metar",
    "nasa_cmr": "nasa.cmr",
    "nasa_firms": "nasa.firms",
    "noaa_delivery": "noaa",
    "noaa_glm": "noaa.goes-r",
    "noaa_goes_housekeeping": "noaa.goes-r",
    "noaa_kp": "noaa.space-weather",
    "noaa_ospo": "noaa",
    "noaa_rtsw": "noaa.space-weather",
    "noaa_swpc": "noaa.goes-r",
    "usgs_hans": "usgs.volcanoes",
    "usgs_landsat": "usgs.landsat",
    "usgs_quakes": "usgs.earthquakes",
    "usgs_quakes_all": "usgs.earthquakes",
}
_PROVIDERS = {
    "goes-r": "noaa",
    "jpss": "noaa",
    "eos": "nasa",
    "gpm": "nasa",
    "sdo": "nasa",
    "landsat": "usgs",
}


def repositories():
    """Assign all physical writers and fail closed when the feed list changes."""
    declared = {p.parent.name for p in ROOT.glob("sources/*/source.toml")}
    if declared != _SOURCES.keys():
        raise ValueError("Assign a provider namespace to every declared source")
    return {
        "constellation_atlas": ["products"],
        **{
            f"constellation_source_{name}": path.split(".")
            for name, path in _SOURCES.items()
        },
        **{name: ["operations"] for name in OPERATIONS},
    }


def satellites():
    """Use the same enabled spacecraft and stable NORAD IDs as Dataviz."""
    rows = {}
    for path in sorted(ROOT.glob("constellations/*/constellation.toml")):
        group = tomllib.loads(path.read_text())
        if not group.get("enabled", True):
            continue
        fleet = path.parent.name
        for number, body in group.get("satellites", {}).items():
            name = body["name"]
            slug = re.sub("[^a-z0-9]+", "-", name.lower()).strip("-")
            key = f"{_PROVIDERS[fleet]}.{fleet}.{slug}"
            if key in rows or not slug:
                raise ValueError(
                    "Check the spacecraft names in the constellation registry"
                )
            rows[key] = name, int(number)
    return rows


def namespaces():
    """Parents precede direct children. Preserve native component boundaries."""
    paths = set(satellites()) | {".".join(v) for v in repositories().values()}
    parents = {
        ".".join(p.split(".")[:i]) for p in paths for i in range(1, p.count(".") + 2)
    }
    if len(parents) > 32:
        raise ValueError("The Huron reader profile supports up to 32 namespaces")
    return sorted(parents, key=lambda p: (p.count("."), p))


def destination():
    return {
        "registrations": [
            {"name": name, "location": f"{BASE}{'/'.join(levels)}/{name}/"}
            for name, levels in sorted(repositories().items())
        ]
    }
