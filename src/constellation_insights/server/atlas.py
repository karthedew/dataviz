"""The repository's optional globe shell, backed by the bundled sample week."""

from functools import cache, lru_cache
from threading import Lock

_lock = Lock()


@cache
def _sample():
    # Only the atlas adapter needs a store. All dates use one fixed publication.
    import icechunk as ic

    from ..storage.store import Atlas, ingest

    repo = ic.Repository.create(ic.in_memory_storage())
    return Atlas(repo, snapshot=ingest(repo))


@lru_cache(maxsize=5)
def _document(satellites, layers, interval):
    from ..storage.history import RangeAtlas, publications
    from ..ui.plots import overview

    sample = _sample()
    if interval:
        sample = RangeAtlas(sample.repo, publications(sample, pinned=True), *interval)
    slot = "<!--notebook-directory-->"
    figure = overview(sample, satellites=satellites, layers=layers)
    document = figure.document(assets_url="/assets", notebook_shell=slot)
    return document.split(slot, 1)


def warm(app):
    """Publish the bundled sample before the first visitor asks for the atlas."""
    with _lock:
        _sample()


def render_atlas(app, directory, interval):
    # Cache bounded, immutable map data only. Insert navigation per request.
    with _lock:
        start, end = _document(app.satellites, app.layers, interval)
    return start + directory + end
