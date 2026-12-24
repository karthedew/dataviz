"""Discover trusted algorithm packages and materialize their outputs before commit."""

import hashlib
import json
import re
import runpy
import tomllib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np
import xarray as xr
import zarr

from constellation_insights.config.catalog import (
    OBSERVATIONS,
    PAGES,
    ROOT,
    SPECIAL_GROUPS,
)

ALGORITHMS = ROOT / "algorithms"
_INPUTS = SPECIAL_GROUPS | {f"observations/{key}" for key in OBSERVATIONS}
_FIELDS = {
    "id",
    "version",
    "name",
    "description",
    "kind",
    "pages",
    "inputs",
    "parameters",
    "entrypoint",
}


@dataclass(frozen=True)
class Algorithm:
    """Only the manifest and digests are persisted. Readers never execute a plugin."""

    manifest: dict
    script: Path
    code_hash: str

    @property
    def key(self) -> str:
        return f"{self.manifest['id']}@{self.manifest['version']}"

    def catalog_entry(self, hashes: dict) -> dict:
        inputs = {
            alias: hashes[path] for alias, path in self.manifest["inputs"].items()
        }
        return {
            **self.manifest,
            "key": self.key,
            "group": f"derived/{self.manifest['id']}/{self.manifest['version']}",
            "input_hashes": inputs,
            "code_hash": self.code_hash,
        }


def _algorithm(file: Path) -> Algorithm:
    doc = tomllib.loads(file.read_text(encoding="utf-8"))
    if extra := doc.keys() - _FIELDS:
        raise ValueError(f"unknown fields {sorted(extra)}")
    for key in ("id", "name", "version", "description", "kind"):
        if not isinstance(doc.get(key), str) or not doc[key].strip():
            raise ValueError(f"missing or invalid {key}")
    if not re.fullmatch("[a-z][a-z0-9_]*", doc["id"]):
        raise ValueError("id must be a lowercase identifier")
    if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", doc["version"]):
        raise ValueError("version must be major.minor.patch")
    if doc["kind"] not in {"series", "storms"}:
        raise ValueError("kind must be series or storms")
    pages = doc.get("pages")
    if (
        not isinstance(pages, list)
        or not pages
        or set(pages) - PAGES.keys()
        or len(set(pages)) != len(pages)
    ):
        raise ValueError(f"choose unique science pages from {sorted(PAGES)}")
    inputs = doc.get("inputs")
    if (
        not isinstance(inputs, dict)
        or not inputs
        or any(not alias or path not in _INPUTS for alias, path in inputs.items())
    ):
        raise ValueError(
            f"inputs must reference published groups from {sorted(_INPUTS)}"
        )
    if doc["kind"] == "storms" and (
        "lightning" not in pages or inputs.get("flashes") != "storms"
    ):
        raise ValueError(
            "storm replay requires the lightning page and flashes from storms"
        )
    if not isinstance(doc.setdefault("parameters", {}), dict):
        raise TypeError("parameters must be a table")
    json.dumps(doc, allow_nan=False)
    entry = doc.setdefault("entrypoint", "compute.py:compute")
    if entry == "constellation_data.publishing.aggregations:compute":
        script = Path(__file__).with_name("aggregations.py")
    elif entry == "compute.py:compute":
        script = file.with_name("compute.py")
    else:
        raise ValueError(
            "expected local compute.py:compute or constellation_data.publishing.aggregations:compute"
        )
    code = script.read_bytes()
    compile(code, str(script), "exec")
    return Algorithm(doc, script, hashlib.sha256(code).hexdigest())


def load_algorithms(root: Path = ALGORITHMS) -> list[Algorithm]:
    algorithms = {}
    for file in sorted(root.glob("*/algorithm.toml")):
        try:
            algorithm = _algorithm(file)
            if algorithm.key in algorithms:
                raise ValueError(f"duplicate product {algorithm.key}")
            algorithms[algorithm.key] = algorithm
        except (TypeError, ValueError, SyntaxError, OSError) as exc:
            raise ValueError(f"{file}: {exc}") from exc
    if not algorithms:
        raise ValueError(f"No */algorithm.toml under {root}")
    return list(algorithms.values())


def _validate_series(ds: xr.Dataset, hours: int | None):
    for field in ("source", "variable", "unit"):
        if not isinstance(ds.attrs.get(field), str) or not ds.attrs[field]:
            raise ValueError(f"missing series {field}")
    if (
        "time" not in ds.indexes
        or not ds.sizes.get("time")
        or any(ds[key].dims != ("time",) for key in ("time", "value", "count"))
    ):
        raise ValueError("expected value and count on a time axis")
    times, values, counts = ds.time.values, ds.value.values, ds["count"].values
    if (
        times.dtype.kind != "M"
        or np.isnat(times).any()
        or (times[1:] <= times[:-1]).any()
        or values.dtype.kind not in "iuf"
        or counts.dtype.kind not in "iu"
        or (counts < 0).any()
        or np.isinf(values).any()
        or not np.array_equal(np.isnan(values), counts == 0)
    ):
        raise ValueError(
            "expected ordered times, nonnegative counts and gaps for empty bins"
        )
    # Product charts allocate equal space to each bin. Preserve empty intervals
    # so a gap cannot silently compress the time axis or shift replay timestamps.
    steps = np.diff(times)
    if steps.size and (steps != steps[0]).any():
        raise ValueError("expected regularly spaced times, including empty bins")
    if hours is not None and (
        type(hours) is not int
        or hours <= 0
        or (steps != np.timedelta64(hours, "h")).any()
    ):
        raise ValueError(
            "hours must be a positive integer matching the series interval"
        )


def _validate_storms(ds: xr.Dataset, flashes: xr.Dataset):
    """Every published flash must be traceable to one original observation."""
    ids = ds.source_obs.values
    if (
        ds.source_obs.dims != ("obs",)
        or ids.dtype.kind not in "iu"
        or len(np.unique(ids)) != len(ids)
        or (ids < 0).any()
        or (ids >= flashes.sizes["obs"]).any()
    ):
        raise ValueError("invalid source_obs membership")
    for field in ("time", "value", "lat", "lon", "label"):
        if not np.array_equal(ds[field].values, flashes[field].values[ids]):
            raise ValueError(f"cluster changed the source {field}")
    catalog = ds.attrs["storms"]
    keys = [s["id"] for s in catalog]
    if len(set(keys)) != len(keys) or set(keys) != set(ds.storm.values):
        raise ValueError("storm catalog disagrees with flash membership")
    for item in catalog:
        times = ds.time.values[ds.storm.values == item["id"]]
        lat, lon = item["center"]
        start, end = (datetime.fromisoformat(item[k]) for k in ("start", "end"))
        if (
            not item["title"]
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", item["id"])
            or not (-90 <= lat <= 90 and -180 <= lon <= 180)
            or start.tzinfo is None
            or end.tzinfo is None
            or start.timestamp()
            > times.min().astype("datetime64[us]").astype(int) / 1e6
            or end.timestamp() <= times.max().astype("datetime64[us]").astype(int) / 1e6
            or item.get("flash_count", len(times)) != len(times)
        ):
            raise ValueError(f"invalid storm catalog entry {item['id']}")


def _compute(algorithm: Algorithm, store) -> xr.Dataset:
    doc = algorithm.manifest
    inputs = {
        role: xr.open_zarr(store, group=group, consolidated=False, chunks=None)
        for role, group in doc["inputs"].items()
    }
    compute = runpy.run_path(str(algorithm.script))["compute"]
    ds = compute(inputs, dict(doc["parameters"]))
    if not isinstance(ds, xr.Dataset):
        raise TypeError("compute must return an xarray Dataset")
    if doc["kind"] == "series":
        _validate_series(ds, doc["parameters"].get("hours"))
        source = inputs.get("observations")
        ds = ds.assign_attrs(
            title=doc["name"],
            description=doc["description"],
            agency=ds.attrs["source"],
            source_url=source.attrs.get("source_url", "") if source is not None else "",
        )
    else:
        _validate_storms(ds, inputs["flashes"])
    return ds


def materialize(session, hashes: dict, algorithms: list[Algorithm]) -> bool:
    """Recompute affected products inside the same unpublished session as their inputs."""
    root = zarr.open_group(session.store, mode="a", zarr_format=3)
    old = {p["key"]: p for p in root.attrs.get("products", [])}
    current = {}
    for algorithm in algorithms:
        if set(algorithm.manifest["inputs"].values()) - hashes.keys():
            # Some snapshots lack the optional high-cadence flashes or volcanic data.
            continue
        entry = algorithm.catalog_entry(hashes)
        if old.get(algorithm.key) == entry:
            current[algorithm.key] = entry
            continue
        try:
            result = _compute(algorithm, session.store)
            if entry["kind"] == "storms" and not result.sizes["obs"]:
                continue
            current[algorithm.key] = entry
            result = result.drop_encoding().assign_attrs(product=entry)
            result.to_zarr(
                session.store,
                group=entry["group"],
                mode="w",
                consolidated=False,
                zarr_format=3,
            )
        except Exception as exc:
            raise ValueError(f"Failed to derive {algorithm.key}: {exc}") from exc
    if current == old:
        return False
    for key in old.keys() - current.keys():
        del root[old[key]["group"]]
    root.attrs["products"] = list(current.values())
    return True
