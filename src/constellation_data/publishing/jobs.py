"""One publication. Collect or cut a week into a private directory, then commit once."""

import json
import os
import shutil
import subprocess
import sys
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import icechunk as ic
import numpy as np

from constellation_insights.config.catalog import OBSERVATIONS, ROOT
from constellation_insights.config.registry import REGISTRY, load_registry

from ..storage import polaris
from ..storage.lake import (
    KEEP_HISTORY,
    KEEP_OVERWRITTEN,
    KEEP_SNAPSHOTS,
    Lake,
    expired_refs,
)
from ..storage.store import (
    Atlas,
    _path,
    ingest,
    primary_observations,
    repository,
    writing,
)
from .products import ALGORITHMS, load_algorithms, materialize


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
        file = folder / name
        if not file.is_file():
            raise ValueError(f"The batch has no {name}")
        return json.loads(file.read_bytes())

    tracks = read("orbits.json")
    start = datetime.fromisoformat(tracks["start"])
    end = cutoff(start + timedelta(days=7))
    if requested and requested != end:
        raise ValueError("Orbit window does not match requested cutoff")
    for name in ("volcanoes.json", "volcano_events.json"):
        data = read(name)
        since, until = (datetime.fromisoformat(data[k]) for k in ("start", "end"))
        # The volcano page says so when the notices stop before the week does.
        stops = name == "volcanoes.json" and since < until < end
        if since != start or (until != end and not stops):
            raise ValueError(f"Mismatched window in {name}")
        if name == "volcano_events.json":
            for layer in ("fire", "earthquake"):
                if not isinstance(data.get(layer, {}).get("records"), list):
                    raise TypeError(f"Missing regional observations for {layer}")
    needed = primary_observations()
    for key in OBSERVATIONS:
        if key not in needed and not (folder / f"samples/{key}.json").is_file():
            continue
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
    """Remote publication is serialized by the Airflow writer pool."""
    if polaris.enabled():
        yield repository(write=True)
        return
    with writing(_path()):
        yield repository(_path())


def derive(*, algorithms: Path = ALGORITHMS, dry_run: bool = False) -> dict:
    """Publish only changed products from the current local branch without fetching data."""
    import zarr

    recipes = load_algorithms(algorithms)
    with local_writer() as repo:
        session = repo.writable_session("main")
        if repo.lookup_snapshot(session.snapshot_id).parent_id is None:
            raise ValueError(
                "Publish observations with constellation-insights refresh or ingest first"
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
    repo,
    folder: Path,
    registry: dict,
    end: datetime,
    *,
    algorithms: Path = ALGORITHMS,
    branch: str = "main",
    live: bool = False,
    source_snapshots: dict[str, str] | None = None,
) -> dict:
    previous = repo.lookup_branch(branch)
    if branch == "main" and repo.lookup_snapshot(previous).parent_id is not None:
        old = Atlas(repo, snapshot=previous).read("orbits").time.values[-1]
        if np.datetime64(end.replace(tzinfo=None)) < old:
            raise ValueError("Refusing to replace a newer replay with a delayed batch")
    snapshot = ingest(
        repo,
        folder,
        registry=registry,
        algorithms=algorithms,
        branch=branch,
        live=live,
        source_snapshots=source_snapshots,
    )
    return {
        "snapshot": snapshot,
        "changed": snapshot != previous,
        "end": end.isoformat(),
    }


def publish_week(
    end: datetime | None = None,
    *,
    registry: Path = REGISTRY,
    algorithms: Path = ALGORITHMS,
    dry_run: bool = False,
) -> dict:
    """Publish the seven days before `end` from what the lake holds, without network.

    The week that ends with the current hour becomes the one the pages follow. Any
    earlier week gets a branch of its own, to be opened by its snapshot id.
    """
    from .weekly import build

    current = cutoff()
    end = current if end is None else cutoff(end)
    if end > current:
        raise ValueError("The week must end by the current hour")
    branch = "main" if end == current else f"week-{end:%Y-%m-%dT%HZ}"
    fleet = load_registry(registry)
    # A collector that is started again removes folders with this prefix.
    with TemporaryDirectory(prefix=f"orbital-{os.getpid()}-") as work:
        folder = Path(work)
        lake = Lake()
        missing = build(lake, end, folder, fleet)
        if gone := [name for name in _needed() if name in missing]:
            why = "; ".join(f"{name}: {missing[name]}" for name in gone)
            raise ValueError(f"The lake cannot fill this week. {why}")
        validate_window(folder, end)
        facts = {"branch": branch, "missing": missing, "source_snapshots": lake.pins}
        if dry_run:
            return (
                _rehearse(folder, fleet, end, algorithms, source_snapshots=lake.pins)
                | facts
            )
        with local_writer() as repo:
            with _branch(repo, branch):
                result = publish(
                    repo,
                    folder,
                    fleet,
                    end,
                    algorithms=algorithms,
                    branch=branch,
                    live=True,
                    source_snapshots=lake.pins,
                )
            if branch == "main" and end.hour == 0:
                name = f"atlas-day-{end:%Y-%m-%d}"
                if name not in repo.list_tags():
                    repo.create_tag(name, result["snapshot"])
            # Remote expiry belongs exclusively to the maintenance DAG.
            if not polaris.enabled():
                _thin(repo)
    return result | facts


def _needed() -> list[str]:
    """The parts of a batch that the pages cannot open without."""
    samples = [f"samples/{key}" for key in sorted(primary_observations())]
    return ["orbits", "stations", *samples, "volcanoes", "volcano_events"]


@contextmanager
def _branch(repo, name: str):
    """Start a week from main, so that what both hold is stored once."""
    if new := name not in repo.list_branches():
        repo.create_branch(name, repo.lookup_branch("main"))
    try:
        yield
    except Exception:
        # Left behind, it would pass for a published week and keep its snapshot.
        if new:
            repo.delete_branch(name)
        raise


def maintain_atlas(now: datetime, *, dry_run=False) -> dict:
    """Apply the same age limit to published replays. Never initialize a store."""
    if polaris.enabled():
        repo = polaris.repository("atlas", write=not dry_run)
        return _thin(repo, now, dry_run=dry_run) if repo is not None else {}
    path = _path()
    if not path.is_dir():
        return {}
    with nullcontext() if dry_run else writing(path):
        storage = ic.local_filesystem_storage(str(path))
        if not ic.Repository.exists(storage):
            return {}
        return _thin(ic.Repository.open(storage), now, dry_run=dry_run)


def _thin(repo, now: datetime | None = None, *, dry_run=False) -> dict:
    """Forget old publications, or one an hour would fill the disk.

    Pages that are still open can read on for two days after a newer one has replaced
    theirs. The newest snapshot of every branch and all tags stay.
    """
    now = now or datetime.now(UTC)
    oldest = now - KEEP_HISTORY
    tags = expired_refs(repo.list_tags(), "atlas-day-%Y-%m-%d", oldest)
    branches = expired_refs(repo.list_branches(), "week-%Y-%m-%dT%HZ", oldest)
    limit = now - KEEP_SNAPSHOTS
    # The newest one from before the limit was in use until some time after it.
    in_use = (s.written_at for s in repo.ancestry(branch="main"))
    limit = next((time for time in in_use if time <= limit), limit)
    report = {
        "expired_tags": tags,
        "expired_branches": branches,
        "expire_before": limit.isoformat(),
    }
    if dry_run:
        return report
    for name in tags:
        repo.delete_tag(name)
    for name in branches:
        repo.delete_branch(name)
    report["expired"] = len(repo.expire_snapshots(older_than=limit))
    report["freed_bytes"] = repo.garbage_collect(limit).bytes_deleted
    if polaris.enabled():
        return report
    # Icechunk moves a copy of its repo file here on every commit and never reads it.
    limit = (now - KEEP_OVERWRITTEN).timestamp()
    for path in (_path() / "overwritten").glob("*"):
        if path.stat().st_mtime < limit:
            path.unlink()
    return report


def _rehearse(
    folder: Path, fleet, end: datetime, algorithms: Path, *, source_snapshots=None
) -> dict:
    """Do everything but the commit to the store."""
    repo = ic.Repository.create(ic.in_memory_storage())
    ingest(
        repo,
        folder,
        registry=fleet,
        algorithms=algorithms,
        live=source_snapshots is not None,
        source_snapshots=source_snapshots,
    )
    return {"dry_run": True, "end": end.isoformat(), "satellites": len(fleet)}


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
        end = validate_window(source, end)
        if dry_run:
            return _rehearse(source, fleet, end, algorithms)
        with local_writer() as repo:
            return publish(repo, source, fleet, end, algorithms=algorithms)
