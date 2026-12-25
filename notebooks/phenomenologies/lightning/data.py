"""Read continuous GLM study windows. A publication can also hold their clusters."""

import hashlib
import json
import tomllib
from dataclasses import dataclass, replace
from datetime import UTC, datetime

import numpy as np
import xarray as xr

from constellation_data.storage.samples import PRACTICE_STORMS, storm_observations
from notebooks.shared import publication

DETECTOR = "algorithms/storm_detection"


@dataclass(frozen=True)
class Source:
    """Flashes of one snapshot, and the study windows that observed them."""

    flashes: xr.Dataset  # flash_id is the row in the whole snapshot
    revision: str
    windows: tuple[tuple[datetime, datetime], ...]
    title: str
    agency: str
    offline: bool = True
    baseline: xr.Dataset | None = None


def digest(*parts):
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:12]


def _utc(text):
    return datetime.fromisoformat(text).astimezone(UTC)


def load(root) -> Source:
    """Use full-cadence cases only. The sampled Overview cannot establish membership."""
    atlas = publication.atlas()
    baseline = None
    if atlas is None:
        raw = (root / "data/storms.json").read_bytes()
        data = storm_observations(json.loads(raw))
        revision = hashlib.sha256(raw).hexdigest()[:12]
    else:
        data = atlas.storms()
        revision = atlas.snapshot if not atlas.period else digest(atlas.period)
        if data is None:
            data = atlas.study("lightning").isel(obs=slice(0, 0))
            data = data.assign_coords(storm=("obs", [])).assign_attrs(storms=[])
        elif not atlas.period:
            baseline = _published(root, atlas)
    data = data.assign_coords(flash_id=("obs", range(data.sizes["obs"])))
    if atlas is not None:
        cases = [s for s in data.attrs["storms"] if s["id"] not in PRACTICE_STORMS]
        data = data.isel(obs=data.storm.isin([s["id"] for s in cases])).assign_attrs(
            storms=cases
        )
    # Regions observed at the same time share one window.
    windows = tuple(
        sorted({(_utc(s["start"]), _utc(s["end"])) for s in data.attrs["storms"]})
    )
    return Source(
        data,
        revision,
        windows,
        data.attrs["title"],
        data.attrs["agency"],
        atlas is None,
        baseline,
    )


def _published(root, atlas):
    """Only reuse results of the declared detector on the same input group."""
    folder = root / DETECTOR
    spec = tomllib.loads((folder / "algorithm.toml").read_text())
    spec["code_hash"] = hashlib.sha256((folder / "compute.py").read_bytes()).hexdigest()
    for product in atlas.products("lightning"):
        if all(
            product[key] == spec[key]
            for key in ("id", "version", "parameters", "inputs", "code_hash")
        ):
            return atlas.derived(product["key"])
    return None


def within(source, start, end) -> Source:
    """Flashes from ``start`` up to ``end``, with the study windows clipped to it."""
    flashes = source.flashes
    naive = [
        np.datetime64(t.astimezone(UTC).replace(tzinfo=None)) for t in (start, end)
    ]
    keep = (flashes.time >= naive[0]) & (flashes.time < naive[1])
    windows = tuple(
        (max(a, start), min(b, end)) for a, b in source.windows if a < end and b > start
    )
    cases = [
        case
        for case in flashes.attrs["storms"]
        if _utc(case["start"]) < end and _utc(case["end"]) > start
    ]
    selected = flashes.isel(obs=keep).assign_attrs(storms=cases)
    clusters = source.baseline
    if clusters is not None:
        # A partial case changes the input and can split an event. Recompute for
        # that range, while complete cases retain their published memberships.
        if not cases or any(
            _utc(c["start"]) < start or _utc(c["end"]) > end for c in cases
        ):
            clusters = None
        else:
            ids = {case["id"] for case in cases}
            catalog = [s for s in clusters.attrs["storms"] if s["source_region"] in ids]
            clusters = clusters.isel(obs=clusters.source_region.isin(list(ids)))
            clusters = clusters.assign_coords(
                flash_id=clusters.source_obs
            ).assign_attrs(storms=catalog)
    return replace(source, flashes=selected, windows=windows, baseline=clusters)
