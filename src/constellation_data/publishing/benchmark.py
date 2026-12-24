"""Time the overview's xarray reads on a single, immutable Icechunk snapshot."""

import json
from statistics import median
from time import perf_counter

import xarray as xr

from constellation_insights.config.catalog import STUDIES

from ..storage.store import Atlas


def measure(atlas: Atlas, repeats: int = 5) -> dict:
    """Alternate order and use fresh sessions to bypass the notebook group cache."""
    groups = ["orbits", "stations", *(f"observations/{s}" for s in STUDIES)]
    workers = atlas.workers if atlas.workers > 1 else 4
    times = {1: [], workers: []}
    reference = None
    for trial in range(repeats):
        for count in reversed(times) if trial % 2 else times:
            start = perf_counter()
            reader = Atlas(atlas.repo, snapshot=atlas.snapshot, workers=count)
            datasets = reader.read_many(groups)
            times[count].append((perf_counter() - start) * 1000)
            if reference is None:
                reference = datasets
            else:
                for group in groups:
                    xr.testing.assert_identical(datasets[group], reference[group])
    serial, parallel = (median(runs) for runs in times.values())
    return {
        "snapshot": atlas.snapshot,
        "groups": groups,
        "decoded_bytes": sum(ds.nbytes for ds in reference.values()),
        "trials_per_mode": repeats,
        "workers": workers,
        "serial_ms": round(serial, 2),
        "parallel_ms": round(parallel, 2),
        "speedup": round(serial / parallel, 2),
    }


if __name__ == "__main__":
    print(json.dumps(measure(Atlas()), indent=2))
