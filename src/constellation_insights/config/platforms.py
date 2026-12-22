"""What can be asked and drawn for the enabled platforms.

`declare.load` reads `constellations/`. A satellite has a NORAD number, a CelesTrak
query and a track. Craft at L1 and ground networks have none of the three.
"""

from dataclasses import replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import xarray as xr

from .declare import DeclarationError, Platform, Source


def orbiters(platforms: dict[str, Platform]) -> dict[str, Platform]:
    return {id: p for id, p in platforms.items() if p.location == "orbit"}


def feeds(platforms: dict[str, Platform]) -> dict[str, list[str]]:
    """The CelesTrak queries to ask, each once, with the NORAD numbers it answers."""
    queries = {}
    for id, platform in orbiters(platforms).items():
        queries.setdefault(platform.feed, []).append(id)
    return queries


def tracks(
    platforms: dict[str, Platform], ephemeris: xr.Dataset
) -> dict[str, xr.Dataset]:
    """Split ephemeris rows by NORAD number. A satellite without rows is left out."""
    import numpy as np

    names = ephemeris["platform"].values
    found = {}
    for id, platform in orbiters(platforms).items():
        if len(rows := np.flatnonzero(names == platform.name)):
            found[id] = ephemeris.isel(obs=rows)
    return found


def narrow(source: Source) -> tuple[Source, list[DeclarationError]]:
    """Leave out the requests for platforms that are switched off.

    A request says whose data it asks for through the dataset it fills, or in `set` or
    `each`, under the name `platform` or that of the field the platform is read from.
    The errors name requests that say nothing while a platform of the source is off.

    A feed that mixes satellites is read while one of them is on, and the contract
    drops the rows of the others. A `map` therefore has to list every satellite.
    """
    columns = {
        short: decl.columns["platform"]
        for short, decl in source.datasets.items()
        if decl.origin != "import"
    }
    enabled = next(iter(source.datasets.values())).platforms
    off = {short for short, column in columns.items() if _is_off(column, enabled)}

    def readers(name):
        return [column for column in columns.values() if column.from_ == (name,)]

    def wanted(name, value):
        if name == "platform" and value in enabled:
            return True
        names = [column.map.get(value, value) for column in readers(name)]
        return any(n in enabled for n in names) or not (names or name == "platform")

    requests, errors = [], []
    for i, request in enumerate(source.requests):
        each = {
            name: tuple(value for value in values if wanted(name, value))
            for name, values in request.each.items()
        }
        if (
            request.dataset in off
            or off == columns.keys()
            or not all(each.values())
            or not all(wanted(*pair) for pair in request.set.items())
        ):
            continue
        told = {*request.set, *each}
        if off and not (
            request.dataset or "platform" in told or any(map(readers, told))
        ):
            problem = (
                f"say whose data this is, because {sorted(off)} can only hold platforms "
                'that are switched off. Add set = { platform = "<name>" }'
            )
            file = f"sources/{source.id}/source.toml"
            errors.append(DeclarationError(file, f"request[{i}]", problem))
        requests.append(replace(request, each=each))
    return replace(source, requests=tuple(requests)), errors


def _is_off(column, enabled):
    """Whether a platform column names only platforms that are switched off."""
    names = {column.const} if column.const else set(column.map.values())
    return bool(names) and not names & enabled.keys()
