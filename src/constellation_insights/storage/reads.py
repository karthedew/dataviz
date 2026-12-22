"""Bound concurrent storage requests without changing notebook event loops."""

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from threading import local

import xarray as xr

_worker = local()


def _entered():
    _worker.active = True


def workers(count: int | None = None) -> int:
    count = (
        int(os.getenv("CONSTELLATION_INSIGHTS_READ_WORKERS", "4"))
        if count is None
        else count
    )
    if not 1 <= count <= 32:
        raise ValueError("Choose between 1 and 32 read workers")
    return count


def parallel(fn, items, count):
    """Preserve request order (including equal timestamps across partitions)."""
    # An archive request can fan out over both datasets and partitions.
    # Only parallelize the outermost fan-out.
    if count == 1 or getattr(_worker, "active", False):
        return list(map(fn, items))
    with ThreadPoolExecutor(max_workers=count, initializer=_entered) as pool:
        return list(pool.map(fn, items))


def load_groups(store, names, count):
    """Open only requested groups; xarray loads each group's variables together.

    The worker owns the asyncio loop even inside a running marimo kernel. Zarr
    also fetches chunks of an individual array concurrently, in either mode.
    """

    def load(group):
        with xr.open_zarr(store, group=group, consolidated=False, chunks=None) as ds:
            return ds.load() if count == 1 else asyncio.run(ds.load_async())

    return dict(zip(names, parallel(load, names, count), strict=True))
