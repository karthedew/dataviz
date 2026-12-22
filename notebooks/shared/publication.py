"""Read the immutable weekly publications selected by the application shell."""

import os
import re
from functools import lru_cache

from constellation_insights.storage.mode import enabled


def _query():
    import marimo as mo

    return mo.query_params().to_dict() if mo.running_in_notebook() else {}


def _read():
    from constellation_insights.storage.store import Atlas

    params = _query()
    pins = params.get("_ci_snapshot")
    if not pins:
        if "_ci_host" in params:
            raise LookupError("The dashboard has no publication. Reload the page.")
        current = Atlas()
        if current.publication.get("live") is not True:
            raise LookupError("Waiting for the first live publication")
        return current.repo, {current.publication["end"]: current.snapshot}
    if not isinstance(pins, str) or not re.fullmatch(
        r"[A-Z0-9]{20}(?:,[A-Z0-9]{20}){0,30}", pins
    ):
        raise ValueError("Invalid publication selection")
    return _publications(pins, os.getenv("CONSTELLATION_INSIGHTS_SNAPSHOT"))


@lru_cache(maxsize=4)
def _publications(pins, configured):
    from constellation_insights.storage.store import Atlas, repository

    if configured and configured != pins:
        raise ValueError("The server is pinned to another publication")
    repo = repository()
    cuts = {}
    for snapshot in pins.split(","):
        reader = Atlas(repo, snapshot=snapshot)
        if reader.publication.get("live") is not True:
            raise LookupError("Select a live publication")
        cuts[reader.publication["end"]] = snapshot
    return repo, cuts


def atlas():
    """The full week for event membership, or the selected multiweek history."""
    if not enabled():
        return None
    from constellation_insights.config.time_range import parse_interval
    from constellation_insights.storage.history import RangeAtlas
    from constellation_insights.storage.store import Atlas

    repo, cuts = _read()
    if len(cuts) == 1:
        return Atlas(repo, snapshot=next(iter(cuts.values())))
    params = _query()
    start, end = parse_interval(params["ci_from"], params["ci_to"])
    return RangeAtlas(repo, cuts, start, end)


def selected(start, end):
    """Read exactly [start, end) from the same pins as Overview."""
    if not enabled():
        return None
    from constellation_insights.storage.history import RangeAtlas

    repo, cuts = _read()
    return RangeAtlas(repo, cuts, start, end)
