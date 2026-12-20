"""The repository's optional globe shell, backed by the bundled sample week."""

from functools import cache, lru_cache
from threading import Lock

_lock = Lock()


@cache
def _sample():
    # Only the atlas adapter needs a store. All dates use one fixed publication.
    import icechunk as ic

    from ..store import Atlas, ingest

    repo = ic.Repository.create(ic.in_memory_storage())
    return Atlas(repo, snapshot=ingest(repo))


@lru_cache(maxsize=5)
def _document(interval):
    from ..history import RangeAtlas, publications
    from ..plots import overview

    sample = _sample()
    if interval:
        sample = RangeAtlas(sample.repo, publications(sample, pinned=True), *interval)
    slot = "<!--notebook-directory-->"
    document = overview(sample).document(assets_url="/assets", notebook_shell=slot)
    return document.split(slot, 1)


def render_atlas(directory, interval):
    # Cache bounded, immutable map data only. Insert navigation per request.
    with _lock:
        start, end = _document(interval)
    return start + directory + end
