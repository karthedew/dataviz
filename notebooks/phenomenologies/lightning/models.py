"""Named Lightning models over the continuous GOES-19 study hour.

A model is a complete pair: which flashes are active, and which flashes the storm
detector clusters. Each one is relative to Baseline, so the result never depends on
the model chosen before it.
"""

import hashlib
import json
import runpy
import tomllib
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

import pandas as pd
import xarray as xr

from constellation_insights.storage.samples import storm_observations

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
    def version(self):
        """What a shared model link was made with. Same choice, same result."""
        return _digest(self.event_run, self.cutoff)


def _digest(*parts):
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:12]


def _utc(text):
    return datetime.fromisoformat(text).astimezone(UTC)


def load(root) -> Source:
    """The bundled study hour. Each flash keeps its row in the file as its ID."""
    raw = (root / "data/storms.json").read_bytes()
    document = json.loads(raw)
    data = storm_observations(document)
    data = data.assign_coords(flash_id=("obs", range(data.sizes["obs"])))
    # Regions observed at the same time share one window.
    windows = tuple(
        sorted({(_utc(s["start"]), _utc(s["end"])) for s in document["storms"]})
    )
    return Source(
        data,
        hashlib.sha256(raw).hexdigest()[:12],
        windows,
        document["title"],
        document["agency"],
    )


def within(source, start, end) -> Source:
    """Flashes from ``start`` up to ``end``, with the study windows clipped to it."""
    flashes = source.flashes
    naive = [t.astimezone(UTC).replace(tzinfo=None) for t in (start, end)]
    keep = (flashes.time >= naive[0]) & (flashes.time < naive[1])
    windows = tuple(
        (max(a, start), min(b, end)) for a, b in source.windows if a < end and b > start
    )
    return Source(
        flashes.isel(obs=keep), source.revision, windows, source.title, source.agency
    )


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


def resolve(source, model, detect) -> Result:
    """Both outputs of a model. ``detect(cutoff, radius_km)`` runs the detector on
    the flashes at or above ``cutoff`` (None for all). Pass a cached one, so that a
    change of measurements alone reuses the detections it already has."""
    flashes = source.flashes
    cutoff = threshold(flashes, model.quantile)
    active = screen(flashes, cutoff)
    given = cutoff if model.detect_on == "active" else None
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
