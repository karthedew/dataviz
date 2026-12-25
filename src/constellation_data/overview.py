"""Resolve publication history once per dashboard and pin the globe and frames."""

import os
from dataclasses import dataclass, replace
from datetime import timedelta
from functools import cache, lru_cache
from threading import Lock
from time import monotonic
from urllib.parse import urlencode

from constellation_insights.config.declare import OWN_DATA
from constellation_insights.notebook_state.time_range import Calendar, stamp

from .storage.mode import published, viewable

_lock = Lock()
REREAD = 300  # seconds that the globe keeps what a study's data.py returned


@cache
def _sample():
    import icechunk as ic

    from .storage.store import Atlas, ingest

    repo = ic.Repository.create(ic.in_memory_storage())
    return Atlas(repo, snapshot=ingest(repo))


@dataclass(frozen=True)
class Selection:
    """Only snapshot IDs and UTC bounds cross into the notebook process."""

    cuts: tuple[tuple[str, str], ...]
    following: bool

    def query(self, state, interval):
        fields = {k: v for k, v in state.values if k != "window"}
        if interval:
            fields.update(zip(("from", "to"), map(stamp, interval)))
        params = {"ci_" + k: v for k, v in fields.items()}
        params["_ci_snapshot"] = ",".join(pin for _, pin in self.cuts)
        return "?" + urlencode(params)


class Publications:
    """One read-only repository per application, with immutable per-request pins."""

    def __init__(self):
        self.lock = Lock()
        self.latest = None
        self.pinned = os.getenv("CONSTELLATION_INSIGHTS_SNAPSHOT")
        self.checked = 0

    def current(self):
        from .storage.history import publications, utc
        from .storage.store import Atlas

        with self.lock:
            now = monotonic()
            if self.latest and now - self.checked < 10:
                return self.latest
            reader = Atlas()
            if not viewable(reader.publication):
                raise LookupError("Waiting for the first live publication")
            if not self.latest or reader.snapshot != self.latest.snapshot:
                cuts = publications(reader, pinned=bool(self.pinned))
                end = utc(reader.publication["end"])
                start = max(
                    min(map(utc, cuts)) - timedelta(days=7), end - timedelta(days=365)
                )
                self.latest = reader
                self.bounds = Calendar(start, end)
                self.cuts = cuts
            self.checked = now
            return self.latest

    def resolve(self, app, params, preferences):
        from .storage.history import slices, utc

        try:
            self.current()
        except ValueError as exc:
            raise LookupError("Invalid publication or reader configuration") from exc
        with self.lock:
            latest, bounds, cuts = self.latest, self.bounds, self.cuts
        choices = tuple(
            replace(c, calendar=bounds) if c.calendar else c for c in app.choices
        )
        app = replace(app, choices=choices)
        state = app.state(params, preferences)
        values = dict(state.values)
        following = not self.pinned and "from" not in values
        pins = ((latest.publication["end"], latest.snapshot),)
        if "from" in values:
            start, end = bounds.interval(values)
            if start < utc(latest.publication["end"]) - timedelta(days=7):
                parts = slices(cuts, start, end)
                ids = {pin for _, _, pin in parts}
                # A range can end in a gap. Preserve an upper bound so a
                # pinned read reports partial coverage rather than rejecting it.
                if parts[-1][1] < end:
                    ids.add(latest.snapshot)
                pins = tuple(
                    sorted((date, pin) for date, pin in cuts.items() if pin in ids)
                )
        return app, state, Selection(pins, following)


@lru_cache(maxsize=5)
def _document(satellites, layers, interval, selection=None, fresh=0):
    from .plots import overview
    from .storage.history import RangeAtlas, publications
    from .storage.store import Atlas, repository

    if selection:
        repo = repository()
        cuts = dict(selection.cuts)
        reader = (
            RangeAtlas(repo, cuts, *interval)
            if interval
            else Atlas(repo, snapshot=selection.cuts[-1][1])
        )
    else:
        reader = _sample()
        if interval:
            reader = RangeAtlas(
                reader.repo, publications(reader, pinned=True), *interval
            )
    slot = "<!--notebook-directory-->"
    figure = overview(reader, satellites=satellites, layers=layers)
    document = figure.document(
        assets_url="/assets",
        notebook_shell=slot,
        snapshot_url="/api/snapshot" if selection and selection.following else None,
    )
    return document.split(slot, 1)


def warm(app):
    """Warm the offline cache only. Never ingest examples on a live server."""
    if not published():
        with _lock:
            _sample()


def _fresh(layers):
    """A publication never changes. What a study reads itself is read again."""
    own = any(item.product.source == OWN_DATA for item in layers or ())
    return int(monotonic() // REREAD) if own else 0


def render_atlas(app, directory, interval, selection=None):
    with _lock:
        start, end = _document(
            app.satellites, app.layers, interval, selection, _fresh(app.layers)
        )
    return start + directory + end


def publications():
    """The live publications, or None when the app shows the bundled sample."""
    return Publications() if published() else None
