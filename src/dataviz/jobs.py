"""One scheduler run. Collect into a private directory, publish once, then exit."""

import json
import os
import shutil
import subprocess
import sys
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import icechunk as ic
import numpy as np

from .catalog import OBSERVATIONS, ROOT
from .products import ALGORITHMS, load_algorithms, materialize
from .registry import REGISTRY, load_registry
from .store import SAMPLES, Atlas, ingest, repository


def cutoff(value: datetime | None = None) -> datetime:
    if value is None:
        return datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    if value.tzinfo is None:
        raise ValueError("The cutoff requires a timezone")
    value = value.astimezone(UTC)
    if value.minute or value.second or value.microsecond:
        raise ValueError("The cutoff must be a whole UTC hour")
    return value


def collect(folder: Path, end: datetime, registry: Path = REGISTRY):
    """All collectors run against one cutoff in isolated script environments."""
    stamp = end.isoformat()

    def run(script, *args):
        subprocess.run(
            ["uv", "run", "--script", ROOT / "scripts" / script, *args],
            check=True,
            cwd=ROOT,
            stdout=sys.stderr,
        )

    run(
        "orbits/refresh.py",
        "--end",
        stamp,
        "--registry",
        registry.resolve(),
        "--output",
        folder / "orbits.json",
    )
    firms = folder / "firms.csv"
    run(
        "observations/refresh.py",
        "--end",
        stamp,
        "--output",
        folder,
        "--save-firms",
        firms,
    )
    run(
        "observations/solar_events.py",
        "--end",
        stamp,
        "--output",
        folder / "solar_events.json",
    )
    notices = folder / "volcanoes.json"
    run("observations/volcanoes.py", "--end", stamp, "--output", notices)
    run(
        "observations/volcano_events.py",
        "--catalog",
        notices,
        "--firms-csv",
        firms,
        "--output",
        folder / "volcano_events.json",
    )


def validate_window(folder: Path, requested: datetime | None) -> datetime:
    def read(name):
        return json.loads((folder / name).read_bytes())

    tracks = read("orbits.json")
    start = datetime.fromisoformat(tracks["start"])
    end = cutoff(start + timedelta(days=7))
    if requested and requested != end:
        raise ValueError("Orbit window does not match requested cutoff")
    for name in ("volcanoes.json", "volcano_events.json"):
        data = read(name)
        if (
            datetime.fromisoformat(data["start"]) != start
            or datetime.fromisoformat(data["end"]) != end
        ):
            raise ValueError(f"Mismatched window in {name}")
        if name == "volcano_events.json":
            for layer in ("fire", "earthquake"):
                if not isinstance(data.get(layer, {}).get("records"), list):
                    raise TypeError(f"Missing regional observations for {layer}")
    for key in OBSERVATIONS:
        rows = read(f"samples/{key}.json")["records"]
        if not rows or any(
            not start <= datetime.fromisoformat(r["time"]) <= end for r in rows
        ):
            raise ValueError(f"Missing or out-of-window observations for {key}")
    if not read("stations.json")["stations"]:
        raise ValueError("Missing station inventory")
    return end


@contextmanager
def local_writer():
    """Serialize publishers that use the same local filesystem repository."""
    import fcntl

    path = Path(os.environ.get("DATAVIZ_STORE", ROOT / ".local/atlas")).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(path.name + ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield repository(path)


def derive(*, algorithms: Path = ALGORITHMS, dry_run: bool = False) -> dict:
    """Publish only changed products from the current local branch without fetching data."""
    import zarr

    recipes = load_algorithms(algorithms)
    with local_writer() as repo:
        session = repo.writable_session("main")
        if repo.lookup_snapshot(session.snapshot_id).parent_id is None:
            raise ValueError(
                "Publish observations with dataviz refresh or ingest first"
            )
        root = zarr.open_group(session.store, mode="r", use_consolidated=False)
        changed = materialize(session, root.attrs["inputs"], recipes)
        result = zarr.open_group(session.store, mode="r", use_consolidated=False)
        keys = [p["key"] for p in result.attrs.get("products", [])]
        snapshot = session.snapshot_id
        if changed and not dry_run:
            snapshot = session.commit("Update derived scientific products")
        return {
            "snapshot": snapshot,
            "changed": changed,
            "dry_run": dry_run,
            "products": keys,
        }


def publish(
    repo, folder: Path, registry: dict, end: datetime, *, algorithms: Path = ALGORITHMS
) -> dict:
    previous = repo.lookup_branch("main")
    if repo.lookup_snapshot(previous).parent_id is not None:
        old = Atlas(repo, snapshot=previous).read("orbits").time.values[-1]
        if np.datetime64(end.replace(tzinfo=None)) < old:
            raise ValueError("Refusing to replace a newer replay with a delayed batch")
    snapshot = ingest(repo, folder, registry=registry, algorithms=algorithms)
    return {
        "snapshot": snapshot,
        "changed": snapshot != previous,
        "end": end.isoformat(),
    }


def refresh(
    *,
    end: datetime | None = None,
    registry: Path = REGISTRY,
    source: Path | None = None,
    algorithms: Path = ALGORITHMS,
    dry_run: bool = False,
) -> dict:
    """Entry point for the CLI or an Airflow task. Failures propagate to the scheduler."""
    fleet = load_registry(registry)
    with TemporaryDirectory(prefix="orbital-") as work:
        if source is None:
            source = Path(work)
            end = cutoff(end)
            collect(source, end, registry)
            solar = json.loads((source / "solar_events.json").read_bytes())
            if datetime.fromisoformat(solar["end"]) != end:
                raise ValueError("Mismatched solar event cutoff")
        # Validate a frozen copy of externally staged files, too.
        else:
            staged = Path(work)
            for file in (*source.glob("*.json"), *source.glob("samples/*.json")):
                target = staged / file.relative_to(source)
                target.parent.mkdir(exist_ok=True)
                shutil.copyfile(file, target)
            source = staged
        # Fixed GLM teaching cases live outside the rolling observation window.
        if not (source / "storms.json").is_file():
            shutil.copyfile(SAMPLES / "storms.json", source / "storms.json")
        end = validate_window(source, end)
        if dry_run:
            test_repo = ic.Repository.create(ic.in_memory_storage())
            ingest(test_repo, source, registry=fleet, algorithms=algorithms)
            return {"dry_run": True, "end": end.isoformat(), "satellites": len(fleet)}
        with local_writer() as repo:
            return publish(repo, source, fleet, end, algorithms=algorithms)
