"""Read the immutable weekly publications selected by the application shell."""

import os
import re
from functools import lru_cache

from constellation_data.storage.mode import published, viewable


def _query():
    import marimo as mo

    return mo.query_params().to_dict() if mo.running_in_notebook() else {}


def _read():
    from constellation_data.storage.store import Atlas

    params = _query()
    pins = params.get("_ci_snapshot")
    if not pins:
        if "_ci_host" in params:
            raise LookupError("The dashboard has no publication. Reload the page.")
        current = Atlas()
        if not viewable(current.publication):
            raise LookupError("Waiting for the first live publication")
        return current.repo, {current.publication["end"]: current.snapshot}
    if not isinstance(pins, str) or not re.fullmatch(
        r"[A-Z0-9]{20}(?:,[A-Z0-9]{20}){0,30}", pins
    ):
        raise ValueError("Invalid publication selection")
    return _publications(pins, os.getenv("CONSTELLATION_INSIGHTS_SNAPSHOT"))


@lru_cache(maxsize=4)
def _publications(pins, configured):
    from constellation_data.storage.store import Atlas, repository

    if configured and configured != pins:
        raise ValueError("The server is pinned to another publication")
    repo = repository()
    cuts = {}
    for snapshot in pins.split(","):
        reader = Atlas(repo, snapshot=snapshot)
        if not viewable(reader.publication):
            raise LookupError("Select a live publication")
        cuts[reader.publication["end"]] = snapshot
    return repo, cuts


def atlas():
    """The full week for event membership, or the selected multiweek history."""
    if not published():
        return None
    from constellation_data.storage.history import RangeAtlas
    from constellation_data.storage.store import Atlas
    from constellation_insights.notebook_state.time_range import parse_interval

    repo, cuts = _read()
    if len(cuts) == 1:
        return Atlas(repo, snapshot=next(iter(cuts.values())))
    params = _query()
    start, end = parse_interval(params["ci_from"], params["ci_to"])
    return RangeAtlas(repo, cuts, start, end)


def selected(start, end):
    """Read exactly [start, end) from the same pins as Overview."""
    if not published():
        return None
    from constellation_data.storage.history import RangeAtlas

    repo, cuts = _read()
    return RangeAtlas(repo, cuts, start, end)


def shown():
    """The data and time range of the app around this notebook, or None outside it."""
    from constellation_insights import state

    if not (values := state()):
        return None
    from notebooks.shared.window import interval

    start, end = interval(values)
    if published():
        return selected(start, end)
    from constellation_data.storage.history import RangeAtlas, publications

    week = sample()
    return RangeAtlas(week.repo, publications(week, pinned=True), start, end)


def sample():
    """The bundled week. It is kept in memory, so its snapshot ID works nowhere else."""
    from constellation_data.overview import _sample

    return _sample()


def is_sample(atlas):
    if published():
        return False
    from constellation_data.overview import _sample

    return bool(_sample.cache_info().currsize) and atlas.repo is _sample().repo
