"""Offline GeoNames search and geographic selection for observation datasets."""

import json
import math
import re
import unicodedata
from dataclasses import dataclass
from functools import cache
from numbers import Real
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import xarray as xr

__all__ = ["Place", "get", "search", "suggest", "within"]

_DECIMAL = r"([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+))"
_PAIR = re.compile(rf"{_DECIMAL}(?:\s*,\s*|\s+){_DECIMAL}")
_EARTH_RADIUS_KM = 6371.0088


@dataclass(frozen=True, slots=True)
class Place:
    """A WGS84 point in degrees. Only gazetteer records have a GeoNames ID."""

    name: str
    lat: float
    lon: float
    id: int | None = None
    country: str = ""
    region: str = ""
    population: int = 0
    capital: bool = False

    def __post_init__(self):
        for value, bound in ((self.lat, 90), (self.lon, 180)):
            if (
                not isinstance(value, Real)
                or isinstance(value, bool)
                or not -bound <= value <= bound
            ):
                raise ValueError("Expected WGS84 latitude and longitude in degrees")

    @property
    def label(self) -> str:
        """City, region and country without empty or repeated adjacent names."""
        parts = []
        for part in (self.name, self.region, self.country):
            if part and (not parts or part != parts[-1]):
                parts.append(part)
        return ", ".join(parts)


def get(geoname_id: int) -> Place | None:
    """Look up a stored GeoNames ID in the bundled cities snapshot."""
    entry = _index().get(geoname_id)
    return entry[0] if entry else None


def search(query: str) -> Place | None:
    """Return the best city or decimal latitude, longitude match, or None."""
    matches = suggest(query, limit=1)
    return matches[0] if matches else None


def suggest(query: str, limit: int = 8) -> list[Place]:
    """Rank exact names, prefixes and word prefixes, then larger populations.

    Add a region or country to narrow a city search, e.g. "Paris, TX".
    Coordinates accept a comma or whitespace between latitude and longitude.
    """
    query = query.strip()
    if limit < 1 or not query:
        return []
    if match := _PAIR.fullmatch(query):
        lat, lon = map(float, match.groups())
        if abs(lat) > 90 or abs(lon) > 180:
            return []
        label = ", ".join(str(x or 0).removesuffix(".0") for x in (lat, lon))
        return [Place(label, lat, lon)]

    first, *rest = query.split(",")
    words = _normalize(first).split()
    if not words:
        return []
    # A comma fixes the end of the name. Otherwise try "New York NY" as
    # "New York, NY" as well as the full name and "New, York NY".
    splits = []
    for n in range(len(words), 0, -1):
        city = " ".join(words[:n])
        qualifier = _normalize(" ".join(words[n:] + rest))
        splits.append((city, qualifier))
        if rest:
            break

    ranks = [[], [], []]
    for place, names, qualifiers in _index().values():
        best = 3
        for city, qualifier in splits:
            for name in names:
                if name == city:
                    rank = 0
                elif name.startswith(city):
                    rank = 1
                elif " " + city in name:
                    rank = 2
                else:
                    continue
                if rank < best and (
                    not qualifier or any(q.startswith(qualifier) for q in qualifiers)
                ):
                    best = rank
            if best == 0:
                break
        if best < 3 and len(ranks[best]) < limit:
            ranks[best].append(place)
        if len(ranks[0]) == limit:
            break
    return (ranks[0] + ranks[1] + ranks[2])[:limit]


def _normalize(name: str) -> str:
    letters = unicodedata.normalize("NFKD", name).lower()
    unmarked = "".join(
        c for c in letters if not unicodedata.category(c).startswith("M")
    )
    return re.sub(r"[\W_]+", " ", unmarked).strip()


@cache
def _index():
    """Keep one set of normalized region and country names per admin code."""
    data = json.loads((Path(__file__).parent / "assets/places.json").read_bytes())
    qualifiers = {}
    index = {}
    for identifier, name, lat, lon, population, code, capital, *aliases in data[
        "cities"
    ]:
        iso, admin = code.split(".")
        region, country = data["regions"][code], data["countries"][iso]
        if code not in qualifiers:
            regions = [_normalize(s) for s in (admin, region) if s]
            countries = [_normalize(s) for s in (iso, country) if s]
            both = [f"{r} {c}" for r in regions for c in countries]
            qualifiers[code] = regions + countries + both
        place = Place(
            name, lat, lon, identifier, country, region, population, bool(capital)
        )
        names = tuple(map(_normalize, [name, *aliases]))
        index[identifier] = place, names, qualifiers[code]
    return index


# Notebook help inspects this signature before the optional import runs.
def within(dataset: "xr.Dataset", place: Place, *, radius_km: float) -> "xr.Dataset":  # noqa: UP037
    """Select observations within an inclusive great-circle radius of a place.

    Use a spherical Earth of radius 6371.0088 km and ignore altitude or depth.
    Aligned 1-D lat and lon values must be in degrees. Missing and out-of-range
    rows are excluded. The result retains source order and IDs and adds the
    distance_km coordinate. Only the two location arrays are needed to filter.
    """
    import numpy as np
    import xarray as xr

    if not isinstance(dataset, xr.Dataset):
        raise TypeError("Expected an xarray Dataset")
    if not isinstance(place, Place):
        raise TypeError("Expected a Place. Check that the search found a match.")
    if (
        not isinstance(radius_km, Real)
        or isinstance(radius_km, bool)
        or not math.isfinite(radius_km)
        or radius_km <= 0
    ):
        raise ValueError("radius_km must be finite and positive")
    if "distance_km" in dataset or "distance_km" in dataset.dims:
        raise ValueError("Rename the existing distance_km before selecting a radius")
    if (
        "lat" not in dataset
        or "lon" not in dataset
        or dataset.lat.ndim != 1
        or dataset.lat.dims != dataset.lon.dims
        or any(dataset[k].dtype.kind not in "iuf" for k in ("lat", "lon"))
    ):
        raise ValueError("Expected numeric lat and lon on the same single dimension")
    dim = dataset.lat.dims[0]
    lat, lon = (np.asarray(dataset[k].values, dtype=float) for k in ("lat", "lon"))
    valid = np.flatnonzero((np.abs(lat) <= 90) & (np.abs(lon) <= 180))
    phi = np.deg2rad(lat[valid])
    center = np.deg2rad(place.lat)
    delta = np.deg2rad(lon[valid] - place.lon)
    h = (
        np.sin((phi - center) / 2) ** 2
        + np.cos(phi) * np.cos(center) * np.sin(delta / 2) ** 2
    )
    km = 2 * _EARTH_RADIUS_KM * np.arcsin(np.sqrt(np.clip(h, 0, 1)))
    keep = km <= radius_km
    return dataset.isel({dim: valid[keep]}).assign_coords(
        distance_km=(dim, km[keep], {"units": "km"})
    )
