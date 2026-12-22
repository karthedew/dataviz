"""Named Lightning models over continuous GLM study windows.

A model is a complete pair: which flashes are active, and which flashes the storm
detector clusters. Each one is relative to Baseline, so the result never depends on
the model chosen before it.
"""

import hashlib
import json
import runpy
import tomllib
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Literal

import numpy as np
import pandas as pd
import xarray as xr

from constellation_insights.storage.samples import PRACTICE_STORMS, storm_observations
from notebooks.shared import publication

DETECTOR = "algorithms/storm_detection"
TIME = "datetime64[ns, UTC]"


@dataclass(frozen=True)
class Model:
    id: str
    title: str
    quantile: float | None  # active flashes are at or above this energy quantile
    radius_km: int
    detect_on: Literal["source", "active"]  # the detector's declared input


MODELS = (
    Model("baseline", "Baseline", None, 25, "source"),
    Model("bright", "Bright flashes", 0.5, 25, "source"),
    Model("compact", "Compact clusters (15 km)", None, 15, "source"),
    Model("bright_clusters", "Bright flash clusters", 0.5, 25, "active"),
    Model("top_clusters", "Top 10% clusters", 0.9, 25, "active"),
)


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


@dataclass(frozen=True)
class Result:
    model: Model
    active: xr.Dataset
    clusters: xr.Dataset  # the detector's output, one row per member flash
    members: pd.DataFrame  # flash_id, storm
    events: pd.DataFrame  # one row per cluster
    cutoff: float | None
    event_run: str  # source revision, detector input and radius
    covered: bool  # False: the range holds no study window, which differs from zero

    @property
    def origin(self):
        return (
            "Published clusters"
            if "product" in self.clusters.attrs
            else "Notebook calculation"
        )

    @property
    def version(self):
        """What a shared model link was made with. Same choice, same result."""
        return _digest(self.event_run, self.cutoff)


def _digest(*parts):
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
        revision = atlas.snapshot if not atlas.period else _digest(atlas.period)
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


def detector(root):
    """The declared storm detector: detect(flashes, radius_km) -> clusters."""
    folder = root / DETECTOR
    compute = runpy.run_path(str(folder / "compute.py"))["compute"]
    manifest = tomllib.loads((folder / "algorithm.toml").read_text(encoding="utf-8"))

    def detect(flashes, radius_km):
        parameters = {**manifest["parameters"], "radius_km": radius_km}
        return compute({"flashes": flashes}, parameters)

    detect.parameters = manifest["parameters"]
    detect.version = manifest["version"]
    return detect


def threshold(flashes, quantile):
    """The energy at a quantile of these flashes. None keeps them all."""
    if quantile is None or not flashes.sizes["obs"]:
        return None
    return float(flashes.value.quantile(quantile))


def screen(flashes, cutoff):
    return flashes if cutoff is None else flashes.isel(obs=flashes.value >= cutoff)


def minute_counts(flashes, windows):
    """Zero displayed flashes is meaningful only for observed minutes."""
    observed = pd.DatetimeIndex([], tz="UTC", name="time")
    for start, end in windows:
        minutes = pd.date_range(
            pd.Timestamp(start).floor("min"),
            end,
            freq="min",
            inclusive="left",
            name="time",
        )
        observed = observed.union(minutes)
    counts = flashes.groupby(flashes.time.dt.floor("min")).size()
    return counts.reindex(observed, fill_value=0).rename("flashes").reset_index()


def resolve(source, model, detect) -> Result:
    """Both outputs of a model. ``detect(cutoff, radius_km)`` runs the detector on
    the flashes at or above ``cutoff`` (None for all). Pass a cached one, so that a
    change of measurements alone reuses the detections it already has."""
    flashes = source.flashes
    cutoff = threshold(flashes, model.quantile)
    active = screen(flashes, cutoff)
    given = cutoff if model.detect_on == "active" else None
    if (
        source.baseline is not None
        and model.detect_on == "source"
        and model.radius_km
        == source.baseline.attrs["product"]["parameters"]["radius_km"]
    ):
        clusters = source.baseline
    else:
        clusters = detect(given, model.radius_km)
    # The detector's own index counts rows of its input. Join on the snapshot's ID.
    members = pd.DataFrame(
        {
            "flash_id": clusters.flash_id.values.astype(int),
            "storm": clusters.storm.values.tolist(),
        }
    )
    visible = members.flash_id.isin(active.flash_id.values)
    shown = members.loc[visible].storm.value_counts()
    events = pd.DataFrame(
        [
            {
                "id": item["id"],
                "title": item["title"],
                "region": item["source_region"],
                "start": pd.Timestamp(item["start"]),
                "end": pd.Timestamp(item["end"]),
                "first_flash": pd.Timestamp(item["first_flash"]),
                "lat": item["center"][0],
                "lon": item["center"][1],
                "members": item["flash_count"],
                "visible": int(shown.get(item["id"], 0)),
                "peak_per_minute": item["peak_per_minute"],
            }
            for item in clusters.attrs["storms"]
        ],
        columns=[
            *("id", "title", "region", "start", "end", "first_flash", "lat", "lon"),
            *("members", "visible", "peak_per_minute"),
        ],
    )
    # Zero events still have the types of events.
    events = events.astype(
        {"start": TIME, "end": TIME, "first_flash": TIME, "lat": float, "lon": float}
        | dict.fromkeys(("members", "visible", "peak_per_minute"), int)
    )
    # The flashes that went in, not the range, decide whether two runs are the same.
    used = screen(flashes, given).flash_id.values.astype(int).tolist()
    event_run = _digest(source.revision, used, model.radius_km)
    return Result(
        model,
        active,
        clusters,
        members,
        events,
        cutoff,
        event_run,
        bool(source.windows),
    )
