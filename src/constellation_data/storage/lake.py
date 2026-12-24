"""Versioned storage for everything collected or computed.

    <owner>/                one Icechunk repository per source or product
        <dataset>/          what was collected: counts, dates, platforms, columns
            <partition>/    the rows of one day or month, in arrival order

`write` merges by key, so collecting the same feed twice changes nothing.
`Lake` opens each repository at one snapshot, so a page cannot mix two versions.
"""

import fcntl
import json
import operator
import os
import re
import shutil
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Lock

import icechunk as ic
import numpy as np
import pandas as pd
import xarray as xr
import zarr
from zarr.errors import GroupNotFoundError

from constellation_insights._paths import project_root
from constellation_insights.config.declare import Dataset, suggest

from . import polaris, reads
from .contract import (
    EPOCH_UNITS,
    GRID_AXES,
    OPEN,
    attributes,
    check,
    key_hash,
    to_xarray,
    variables,
)

# Icechunk warns on every open that commits to a local folder must not overlap.
# The lock around each change below is what prevents that.
ic.set_logs_filter("error")

ROOT = project_root()
CHUNK = 4096
# Pages still open keep reading the snapshot they started with for this long.
KEEP_SNAPSHOTS = timedelta(hours=48)
# A daily snapshot also holds rows that `keep` has since dropped, so this adds to
# every dataset's time on disk.
KEEP_HISTORY = timedelta(days=365)
KEEP_OVERWRITTEN = timedelta(hours=24)
# The snapshot Icechunk gives every new repository, before anything is committed.
EMPTY = {
    Path(folder, "1CECHNKREP0F1RSTCMT0") for folder in ("snapshots", "transactions")
}

OPS = {
    "==": operator.eq,
    "!=": operator.ne,
    ">=": operator.ge,
    "<=": operator.le,
    ">": operator.gt,
    "<": operator.lt,
    "in": np.isin,
}


class LakeError(ValueError):
    """The change would make rows already stored wrong or unreadable."""


class NotCollected(LookupError):
    """Nothing has been stored under this dataset id."""


class SnapshotGone(LookupError):
    """The pinned snapshot expired or never existed."""


class UndeclaredRead(LookupError):
    """The reader did not list this dataset."""


@dataclass(frozen=True)
class DatasetInfo:
    id: str
    rows: int
    first: datetime | None  # None while there are no rows
    last: datetime | None
    # {name: {"rows", "first", "last", "instruments"}}, with UTC datetimes
    platforms: dict[str, dict]
    sampling: dict
    attrs: dict  # every attribute as stored


@dataclass(frozen=True)
class WriteResult:
    owner: str
    snapshot: str | None  # None when nothing changed, so nothing was committed
    added: int = 0
    revised: int = 0
    removed: int = 0  # rows a whole feed no longer lists
    # The partitions that changed, by full dataset id.
    changed: dict[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass
class _Change:
    added: int = 0
    revised: int = 0
    removed: int = 0
    partitions: set[str] = field(default_factory=set)


class Lake:
    """Read datasets, each repository at one snapshot for the life of the object."""

    def __init__(
        self,
        path: Path | str | None = None,
        pins: dict[str, str] | None = None,
        allow: set[str] | None = None,
        *,
        workers: int | None = None,
    ):
        self.workers = reads.workers(workers)
        self.path = Path(path) if path else _root()
        self.pins: dict[str, str] = {}  # owner -> snapshot actually opened
        self._wanted = dict(pins or {})
        self._allow = allow
        self._opened = {}
        self._locks = defaultdict(Lock)

    def at(self, pins: dict[str, str]) -> Lake:
        return Lake(self.path, pins, self._allow, workers=self.workers)

    def info(self, id: str) -> DatasetInfo | None:
        """What is stored, read from attributes alone. None if never collected."""
        group = self._dataset(id)
        if group is None:
            return None
        attrs = dict(group.attrs)
        platforms = {
            name: facts | {k: _datetime(facts[k]) for k in ("first", "last")}
            for name, facts in json.loads(attrs["platforms"]).items()
        }
        return DatasetInfo(
            id=id,
            rows=attrs["rows"],
            first=_datetime(attrs["first"]),
            last=_datetime(attrs["last"]),
            platforms=platforms,
            sampling=json.loads(attrs["sampling"]),
            attrs=attrs,
        )

    def read(
        self, id: str, *, start=None, end=None, where=(), columns=None
    ) -> xr.Dataset:
        """Rows with start <= time <= end that pass every where-triple, by time.

        Both ends are included, so a window may end at the newest row. Times are
        datetimes, datetime64 or ISO text, in UTC unless they carry an offset.
        `columns` limits the result, which always has `time`.
        """
        group = self._dataset(id)
        if group is None:
            raise NotCollected(
                f"{id} has no data in the lake. Check the id, or run "
                f"its source or product first"
            )
        schema = json.loads(group.attrs["variables"])
        axes = {}
        if group.attrs["shape"] == "grid":
            axes = {a: group[a][:] for a in GRID_AXES[group.attrs["frame"]]}
        offered = filters = list(schema)
        if axes:
            schema["value"] = schema["total"]
            filters = [c for c in offered if c not in _CELLS]
            offered = [*filters, "value", "count"]
        wanted = offered if columns is None else list(columns)
        for column, choices in [
            *((c, offered) for c in wanted),
            *((c, filters) for c, _, _ in where),
        ]:
            if column not in choices:
                raise ValueError(
                    f"{id} has no column {column!r}, {suggest(column, choices)}"
                )
        for _, op, _ in where:
            if op not in OPS:
                raise ValueError(f"{op!r} is not an operator, use one of {list(OPS)}")
        load = {"time", *wanted}
        if axes and "value" in load:
            load = load - {"value"} | {"total", "count"}

        start = OPEN if start is None else _moment(start)
        end = np.iinfo("int64").max if end is None else _moment(end)
        cells = tuple(len(axis) for axis in axes.values())
        parts = [
            {c: _blank(schema[c], (0, *cells) if c in _CELLS else 0) for c in load}
        ]

        def select(name):
            return _select(group[name], schema, load, start, end, where)

        names = []
        for name in sorted(group.group_keys()):
            opens, closes = _span(name)
            if opens <= end and start < closes:
                names.append(name)
        selected = (
            reads.parallel(select, names, self.workers)
            if len(names) > 1
            else map(select, names)
        )
        parts.extend(part for part in selected if part)
        rows = {c: np.concatenate([part[c] for part in parts]) for c in load}
        order = np.argsort(rows["time"], kind="stable")
        rows = {c: values[order] for c, values in rows.items()}
        if axes and "value" in wanted:
            rows["value"] = np.full(rows["total"].shape, np.nan)
            observed = rows["count"] > 0
            np.divide(rows["total"], rows["count"], out=rows["value"], where=observed)

        facts = {k: v for k, v in group.attrs.items() if k != "variables"}
        names = {c: fact["attrs"] for c, fact in schema.items()}
        names |= {axis: dict(group[axis].attrs) for axis in axes}
        shown = {c: rows[c] for c in dict.fromkeys(["time", *wanted])}
        return to_xarray(shown | axes, names, facts)

    def _dataset(self, id: str) -> zarr.Group | None:
        if self._allow is not None and id not in self._allow:
            declared = json.dumps(sorted({*self._allow, id}))
            raise UndeclaredRead(
                f"{id} is not declared. In the [tool.orbital] header, write "
                f"reads = {declared}"
            )
        owner, name = _split(id)
        root = self._owner(owner)
        return None if root is None else root.get(name)

    def _owner(self, owner: str) -> zarr.Group | None:
        # Parallel queries for different datasets of one owner share one pin.
        with self._locks[owner]:
            if owner not in self._opened:
                self._opened[owner] = self._open(owner)
            return self._opened[owner]

    def _open(self, owner):
        repo = _repository(self.path, owner)
        if repo is None:
            return None
        pin = (
            self._wanted[owner] if owner in self._wanted else repo.lookup_branch("main")
        )
        try:
            session = repo.readonly_session(snapshot_id=pin)
        except (ic.NotFoundError, ic.InvalidInputError) as exc:
            raise SnapshotGone(
                f"{owner} no longer holds snapshot {pin}. Open the current data"
            ) from exc
        try:
            root = zarr.open_group(session.store, mode="r", use_consolidated=False)
        except GroupNotFoundError:
            # The first commit is under way, or its process was killed.
            return None
        self.pins[owner] = pin
        return root

    def status(self) -> dict:
        if self.path is None:
            root = self._owner("_state")
            return dict(root.attrs) if root is not None else {}
        path = self.path / "status.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def write(
    owner: str,
    batches: dict[str, dict],
    decls: dict[str, Dataset],
    *,
    meta: dict,
    whole: Iterable[str] = (),
) -> WriteResult:
    """Merge rows into their partitions by key, in one commit or none.

    `batches` and `decls` are keyed by the short dataset id. Each batch holds the
    stored columns returned by `contract.build`. A known key is overwritten when a
    value differs and its `version` is not older. `meta` goes into the commit.

    `whole` names the batches that list every row from their oldest one on. Stored
    rows of that period that such a batch lacks are removed.
    """

    def change(root):
        return {
            decls[name].id: _upsert(root, name, columns, decls[name], name in whole)
            for name, columns in batches.items()
        }

    return _commit(owner, meta, change)


def replace(
    owner: str,
    dataset: str,
    partitions: dict[str, dict],
    decl: Dataset,
    *,
    meta: dict,
) -> WriteResult:
    """Make whole partitions hold exactly these rows. None left removes one.

    For results that are recomputed. Partitions not named are left alone. Changing
    the columns of a product needs every stored partition in one call.
    """

    def change(root):
        return {decl.id: _replace(root, dataset, partitions, decl)}

    return _commit(owner, meta, change)


def inventory(owner, dataset, since, platform=None, *, end=None) -> dict:
    """Object key -> provider modification time, if the ledger records it."""
    reader = Lake()
    id = f"{owner}/{dataset}"
    info = reader.info(id)
    if not info:
        return {}
    columns = ["object"]
    if "received" in json.loads(info.attrs["variables"]):
        columns.append("received")
    where = [("platform", "==", platform)] if platform else ()
    rows = reader.read(id, start=since, end=end, where=where, columns=columns)
    keys = rows["object"].values.tolist()
    if "received" not in rows:
        return dict.fromkeys(keys)
    return dict(zip(keys, rows.received.values, strict=True))


def seen(owner: str, dataset: str, since, platform: str | None = None) -> set[str]:
    """Objects already in a ledger, for granules that start at `since` or later."""
    return set(inventory(owner, dataset, since, platform))


def tag(pins: dict[str, str], name: str) -> None:
    """Keep these snapshots readable for good, for a notebook copy that pins them."""
    for owner, snapshot in pins.items():
        with _locked(owner):
            repo = _repository(_root(), owner, write=True)
            if repo is None:
                raise SnapshotGone(f"{owner} holds no data, so nothing can be pinned")
            if name in repo.list_tags() and repo.lookup_tag(name) == snapshot:
                continue
            try:
                repo.create_tag(name, snapshot)
            except (ic.NotFoundError, ic.InvalidInputError) as exc:
                raise SnapshotGone(
                    f"{owner} no longer holds snapshot {snapshot}. Open the current data"
                ) from exc


def expired_refs(names, pattern: str, cutoff: datetime) -> list[str]:
    """Select only canonical, dated references managed by the collector."""
    expired = []
    for name in sorted(names):
        try:
            stamp = datetime.strptime(name, pattern).replace(tzinfo=UTC)
        except ValueError:
            continue
        if stamp.strftime(pattern) == name and stamp < cutoff:
            expired.append(name)
    return expired


def maintain(
    owner: str, decls: dict[str, Dataset], now: datetime, *, dry_run: bool = False
) -> dict:
    """Drop rows past `keep`, thin the history and give the space back."""
    with nullcontext() if dry_run else _locked(owner):
        root = _root()
        repo = _repository(root, owner, write=not dry_run)
        if repo is None:
            return {}
        report = _drop_expired(repo, decls, now, dry_run=dry_run)
        tags = repo.list_tags()
        report["expired_tags"] = expired_refs(
            tags, "daily-%Y-%m-%d", now - KEEP_HISTORY
        )
        report["expire_before"] = (now - KEEP_SNAPSHOTS).isoformat()
        if dry_run:
            return report
        today = f"daily-{now:%Y-%m-%d}"
        if today not in tags:
            repo.create_tag(today, repo.lookup_branch("main"))
        for old in report["expired_tags"]:
            repo.delete_tag(old)
        # Expiry keeps the main branch and everything tagged.
        expired = repo.expire_snapshots(older_than=now - KEEP_SNAPSHOTS)
        freed = repo.garbage_collect(now - KEEP_SNAPSHOTS)

        # Icechunk moves a copy of its repo file here on every commit and never
        # removes it. Nothing reads them again.
        limit = (now - KEEP_OVERWRITTEN).timestamp()
        copies = (
            []
            if root is None
            else [
                path
                for path in (root / owner / "overwritten").glob("*")
                if path.stat().st_mtime < limit
            ]
        )
        freed_bytes = freed.bytes_deleted + sum(p.stat().st_size for p in copies)
        for path in copies:
            path.unlink()
    return {
        **report,
        "expired": len(expired),
        "overwritten": len(copies),
        "freed_bytes": freed_bytes,
    }


# Opening and committing


def _root() -> Path | None:
    if polaris.enabled():
        return None
    return Path(os.environ.get("CONSTELLATION_INSIGHTS_LAKE", ROOT / ".local/lake"))


def _split(id: str) -> tuple[str, str]:
    """Find the repository and group of a dataset. Each product has its own."""
    owner, _, name = id.partition("/")
    return (f"derived.{name}" if owner == "derived" else owner), name


def _repository(
    root: Path | None, owner: str, *, create=False, write=False
) -> ic.Repository | None:
    # Owners arrive in page addresses, as part of the pins.
    if not re.fullmatch(r"_?[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)?", owner):
        raise ValueError(f"{owner!r} is not a source or product name")
    if root is None:
        kind, dot, product = owner.partition(".")
        name = (
            f"{kind}_{product}"
            if dot
            else f"source_{owner}"
            if not owner.startswith("_")
            else owner[1:]
        )
        return polaris.repository(name, write=write, create=create)
    folder = (root / owner).resolve()
    storage = ic.local_filesystem_storage(str(folder))
    if ic.Repository.exists(storage):
        return ic.Repository.open(storage)
    if not create:
        return None
    # Icechunk refuses a folder that holds files. A process killed while it created
    # the repository leaves some, but no data. A "#" marks a file not yet published.
    files = (path for path in folder.rglob("*") if path.is_file())
    if (
        folder.exists()
        and {path.relative_to(folder) for path in files if "#" not in path.name}
        <= EMPTY
    ):
        shutil.rmtree(folder)
    return ic.Repository.create(storage)


_LOCKS = defaultdict(Lock)


@contextmanager
def lock(name: str, *, wait=True) -> Iterator[bool]:
    """Local writers share flock; the Airflow pool serializes remote tasks.

    One poll task also has several collector threads sharing the status log.
    """
    root = _root()
    if root is None:
        mutex = _LOCKS[name]
        held = mutex.acquire(blocking=wait)
        try:
            yield held
        finally:
            if held:
                mutex.release()
        return
    path = root / ".locks" / f"{name}.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            yield False
            return
        yield True


def _locked(owner: str):
    return lock(f"{owner}.write")


@contextmanager
def edit_status() -> Iterator[dict]:
    """Keep cursors and pending attempts durable across ephemeral Airflow workers."""
    with lock("status"):
        root = _root()
        if root is None:
            repo = _repository(None, "_state", create=True)
            session = repo.writable_session("main")
            group = zarr.open_group(session.store, mode="a")
            state = dict(group.attrs)
            yield state
            group.attrs.update(state)
            session.commit("Update collection status")
        else:
            state = Lake(root).status()
            yield state
            path = root / "status.json"
            draft = path.with_suffix(".tmp")
            draft.write_text(json.dumps(state, indent=1), encoding="utf-8")
            draft.replace(path)


def _commit(
    owner: str, meta: dict, change: Callable[[zarr.Group], dict[str, _Change]]
) -> WriteResult:
    with _locked(owner):
        repo = _repository(_root(), owner, create=True)
        session = repo.writable_session("main")
        changes = change(zarr.open_group(session.store, mode="a"))
        if not session.has_uncommitted_changes:
            return WriteResult(owner, None)
        added = sum(c.added for c in changes.values())
        revised = sum(c.revised for c in changes.values())
        removed = sum(c.removed for c in changes.values())
        snapshot = session.commit(
            f"{owner}: {added} added, {revised} revised, {removed} removed",
            {**meta, "added": added, "revised": revised, "removed": removed},
        )
    changed = {id: tuple(sorted(c.partitions)) for id, c in changes.items()}
    changed = {id: names for id, names in changed.items() if names}
    return WriteResult(owner, snapshot, added, revised, removed, changed)


# Changing one dataset. Below, `rows` are stored columns without the grid's axes.


def _upsert(root, name, columns, decl, whole) -> _Change:
    change = _Change()
    dataset, rows = _prepare(root, name, columns, decl)
    if not len(rows["time"]):
        return change
    if whole:
        _remove_unlisted(dataset, rows, decl, change)
    if "time" not in decl.key:
        rows = _take_moved(dataset, rows, decl, change)
    for partition, part in by_partition(rows, decl):
        if partition in dataset:
            added, revised = _merge(dataset, partition, part, decl)
        else:
            _create(dataset, partition, part)
            added, revised = len(part["time"]), 0
        if added or revised:
            change.added += added
            change.revised += revised
            change.partitions.add(partition)
    if change.partitions:
        _summarize(dataset, change.partitions)
    return change


def _merge(dataset, partition, rows, decl) -> tuple[int, int]:
    group, schema = dataset[partition], _schema(dataset)
    at = _find(_keys(group, decl), _keys(rows, decl))
    fresh = at < 0
    known = np.flatnonzero(~fresh)
    if decl.version:
        stored = _column(group, decl.version, schema)[at[known]]
        known = known[_rank(rows[decl.version][known]) >= _rank(stored)]
    target = at[known]
    revised = np.zeros(len(known), dtype=bool)
    size = group["time"].shape[0]
    for name, values in rows.items():
        if name not in group:
            _array(group, name, schema[name], (size,))
        array = group[name]
        if len(known):
            stored = array[:]
            differs = _differs(stored[target], values[known])
            stored[target[differs]] = values[known][differs]
            # Only the chunks that hold a revised row are written again.
            step = array.chunks[0]
            for start in np.unique(target[differs] // step) * step:
                array[start : start + step] = stored[start : start + step]
            revised |= differs
        if fresh.any():
            array.resize((size + int(fresh.sum()), *array.shape[1:]))
            array[size:] = values[fresh]
    return int(fresh.sum()), int(revised.sum())


def _take_moved(dataset, rows, decl, change) -> dict:
    """Remove stored rows whose revised time belongs to another partition.

    An earthquake's origin time can move across midnight. Without this the event
    would be stored twice. Returns the batch without rows older than the stored.
    """
    homes = _partitions(rows["time"], decl)
    outdated = np.zeros(len(homes), dtype=bool)
    for partition in sorted(dataset.group_keys()):
        group = dataset[partition]
        at = _find(_keys(group, decl), _keys(rows, decl))
        moved = np.flatnonzero((at >= 0) & (homes != partition))
        if decl.version and len(moved):
            stored = _column(group, decl.version, _schema(dataset))[at[moved]]
            older = _rank(rows[decl.version][moved]) < _rank(stored)
            outdated[moved[older]] = True
            moved = moved[~older]
        if not len(moved):
            continue
        stored = _load(dataset, partition)
        stay = np.ones(len(stored["time"]), dtype=bool)
        stay[at[moved]] = False
        _keep(dataset, partition, stored, stay)
        change.partitions.add(partition)
        # Their new partition is about to count them as added.
        change.added -= len(moved)
        change.revised += len(moved)
    return {c: values[~outdated] for c, values in rows.items()}


def _remove_unlisted(dataset, rows, decl, change) -> None:
    """Remove stored rows that a feed no longer lists, within the period it covers."""
    oldest = rows["time"].min()
    for partition in sorted(dataset.group_keys()):
        if _span(partition)[1] <= oldest:
            continue
        stored = _load(dataset, partition)
        gone = _find(_keys(rows, decl), _keys(stored, decl)) < 0
        gone &= stored["time"] > oldest
        if decl.version:
            # A server may still hand out a copy from before the row was published.
            gone &= _rank(stored[decl.version]) <= _rank(rows[decl.version]).max()
        if gone.any():
            _keep(dataset, partition, stored, ~gone)
            change.removed += int(gone.sum())
            change.partitions.add(partition)


def _keep(dataset, partition, stored, stay) -> None:
    del dataset[partition]
    if stay.any():
        _create(dataset, partition, {c: v[stay] for c, v in stored.items()})


def _replace(root, name, partitions, decl) -> _Change:
    change = _Change()
    before = set(root[name].group_keys()) if name in root else set()
    for partition, columns in partitions.items():
        dataset, rows = _prepare(root, name, columns, decl, partitions)
        if stray := set(_partitions(rows["time"], decl)) - {partition}:
            raise LakeError(
                f"{decl.id}: partition {partition} was given rows of {sorted(stray)}"
            )
        at = np.full(len(rows["time"]), -1)
        if partition in dataset:
            stored = _load(dataset, partition)
            at = _find(_keys(stored, decl), _keys(rows, decl))
            known = at >= 0
            differs = np.zeros(int(known.sum()), dtype=bool)
            for column, values in rows.items():
                differs |= _differs(stored[column][at[known]], values[known])
            same_rows = np.array_equal(at, np.arange(len(stored["time"])))
            if same_rows and not differs.any():
                continue
            change.revised += int(differs.sum())
            del dataset[partition]
        if len(at):
            _create(dataset, partition, rows)
        if len(at) or partition in before:
            change.added += int((at < 0).sum())
            change.partitions.add(partition)
    if change.partitions:
        _summarize(root[name], change.partitions)
    return change


def _prepare(root, name, columns, decl, replaced=()) -> tuple[zarr.Group, dict]:
    """Open the dataset for a checked batch holding one row for each key."""
    facts, names = attributes(decl), variables(decl)
    check(to_xarray(columns, names, facts))
    axes = {}
    if decl.shape == "grid":
        axes = {axis: columns[axis] for axis in GRID_AXES[decl.frame]}
    rows = {c: values for c, values in columns.items() if c not in axes}
    dataset = root.get(name)
    # A batch without rows cannot tell the type of its undeclared columns.
    if dataset is not None and not len(rows["time"]):
        return dataset, rows

    schema = {c: {"dtype": _dtype(v), "attrs": names[c]} for c, v in rows.items()}
    facts["partition"] = decl.partition
    if dataset is not None and (problems := _conflicts(dataset, facts, schema, axes)):
        if not set(dataset.group_keys()) <= set(replaced):
            kind, _, id = decl.id.partition("/")
            file = f"sources/{kind}/source.toml"
            if kind == "derived":
                file = f"algorithms/{id}/algorithm.toml"
            raise LakeError(
                f"{file}: {decl.id} does not fit the rows already stored: "
                f"{'; '.join(problems)}. Undo that, or use a new id"
            )
        del root[name]
        dataset = None
    if dataset is None:
        dataset = root.create_group(name)
        for axis, values in axes.items():
            dataset.create_array(
                axis, data=values, dimension_names=(axis,), attributes=names[axis]
            )
        _summarize(dataset, ())
    facts["variables"] = json.dumps(schema)
    stored = dict(dataset.attrs)
    if any(stored.get(key) != value for key, value in facts.items()):
        dataset.attrs.update(facts)

    # Where a key repeats, keep its highest version, or the last one given.
    keys = _keys(rows, decl)
    order = np.arange(len(keys))
    if decl.version:
        order = np.argsort(_rank(rows[decl.version]), kind="stable")
    order = order[np.argsort(keys[order], kind="stable")]
    last = np.ones(len(keys), dtype=bool)
    last[:-1] = keys[order][1:] != keys[order][:-1]
    return dataset, {c: values[np.sort(order[last])] for c, values in rows.items()}


def _conflicts(dataset, facts, schema, axes) -> list[str]:
    """Say what would make the stored rows wrong or impossible to join."""
    problems = [
        f"{key} was {dataset.attrs[key]!r} and is now {facts[key]!r}"
        for key in ("frame", "shape", "key", "partition")
        if dataset.attrs[key] != facts[key]
    ]
    problems += [
        f"the grid has other {axis} cells"
        for axis, values in axes.items()
        if axis in dataset and not np.array_equal(dataset[axis][:], values)
    ]
    stored = _schema(dataset)
    for name, old in stored.items():
        if name not in schema:
            problems.append(f"column {name!r} is gone")
        elif (was := _meaning(old)) != (now := _meaning(schema[name])):
            problems.append(f"{name!r} was {was} and is now {now}")
    problems += [
        f"new column {name!r} is {schema[name]['dtype']}, which cannot say "
        f"that older rows have no value"
        for name in schema.keys() - stored.keys()
        if _missing(schema[name]) is None
    ]
    return problems


def _summarize(dataset, changed: Iterable[str]) -> None:
    """Count the changed partitions again and total them for the dataset."""
    for partition in set(changed) & set(dataset.group_keys()):
        group = dataset[partition]
        found = [c for c in ("time", "platform", "instrument") if c in group]
        coverage = _coverage({c: group[c][:] for c in found})
        group.attrs["platforms"] = json.dumps(coverage)
    parts = {}
    for _, group in dataset.groups():
        for name, part in json.loads(group.attrs["platforms"]).items():
            parts.setdefault(name, []).append(part)
    platforms = {name: _total(parts[name]) for name in sorted(parts)}
    whole = _total(platforms.values())
    del whole["instruments"]
    dataset.attrs.update(whole | {"platforms": json.dumps(platforms)})


def _coverage(rows) -> dict[str, dict]:
    """Rows, dates and instruments of each platform."""
    result = {}
    names, which = np.unique(rows["platform"], return_inverse=True)
    for i, name in enumerate(names):
        mine = which == i
        instruments = (
            np.unique(rows["instrument"][mine]) if "instrument" in rows else []
        )
        result[str(name)] = {
            "rows": int(mine.sum()),
            "first": _text(rows["time"][mine].min()),
            "last": _text(rows["time"][mine].max()),
            "instruments": [str(i) for i in instruments if i],
        }
    return result


def _total(parts: Iterable[dict]) -> dict:
    # ISO text of one length sorts like the times it stands for.
    parts = list(parts)
    return {
        "rows": sum(part["rows"] for part in parts),
        "first": min((part["first"] for part in parts), default=None),
        "last": max((part["last"] for part in parts), default=None),
        "instruments": sorted({i for part in parts for i in part["instruments"]}),
    }


def _drop_expired(repo, decls, now, *, dry_run: bool) -> dict:
    """Keep the cutoff itself, including when it falls inside a day or month."""
    session = (
        repo.readonly_session(branch="main")
        if dry_run
        else repo.writable_session("main")
    )
    root = zarr.open_group(
        session.store, mode="r" if dry_run else "a", use_consolidated=False
    )
    dropped, trimmed = [], {}
    for name, decl in decls.items():
        if decl.keep is None or name not in root:
            continue
        dataset = root[name]
        limit = _moment(now - decl.keep)
        changed = []
        for partition in sorted(dataset.group_keys()):
            start, stop = _span(partition)
            if start >= limit:
                continue
            key = f"{decl.id}/{partition}"
            # Whole expired partitions need no array reads. Operating periods
            # are filed by start date, but an open station never expires.
            if stop > limit or decl.keep_from == "end":
                times = dataset[partition][decl.keep_from][:]
                stay = (times >= limit) | (times == OPEN)
                if stay.all():
                    continue
                if stay.any():
                    trimmed[key] = int((~stay).sum())
                    if not dry_run:
                        _keep(dataset, partition, _load(dataset, partition), stay)
                    changed.append(partition)
                    continue
            dropped.append(key)
            changed.append(partition)
            if not dry_run:
                del dataset[partition]
        if changed and not dry_run:
            _summarize(dataset, changed)
    report = {"dropped": dropped, "trimmed_rows": trimmed}
    if (dropped or trimmed) and not dry_run:
        session.commit("Apply archive retention", report)
    return report


# One partition

_CELLS = ("total", "count", "value")


def _create(dataset, partition, rows) -> None:
    group, schema = dataset.create_group(partition), _schema(dataset)
    for name, values in rows.items():
        _array(group, name, schema[name], values.shape)[:] = values


def _array(group, name, fact, shape) -> zarr.Array:
    """Create a column that reads as missing until it is written."""
    missing = _missing(fact)
    text = fact["dtype"] == "string"
    return group.create_array(
        name,
        shape=shape,
        # A grid is read and replaced one time at a time.
        chunks=(1, *shape[1:]) if len(shape) > 1 else (CHUNK,),
        dtype=np.dtypes.StringDType() if text else fact["dtype"],
        fill_value=0 if missing is None else missing,
        dimension_names=("time", "y", "x")[: len(shape)]
        if len(shape) > 1
        else ("obs",),
        attributes=fact["attrs"],
    )


def _load(dataset, partition) -> dict:
    group, schema = dataset[partition], _schema(dataset)
    return {name: _column(group, name, schema) for name in schema}


def _column(group, name, schema) -> np.ndarray:
    """One stored column. Partitions older than the column read as missing."""
    array = group.get(name)
    if array is None:
        return _blank(schema[name], group["time"].shape[0])
    return array[:]


def _select(group, schema, load, start, end, where) -> dict:
    time = group["time"][:]
    loaded = {"time": time}
    keep = (time >= start) & (time <= end)
    for name, op, value in where:
        if not keep.any():
            return {}
        if name not in loaded:
            loaded[name] = _column(group, name, schema)
        values = loaded[name]
        if schema[name]["attrs"].get("units") == EPOCH_UNITS:
            # As dates, so that an open end is neither before nor after anything.
            values = values.astype("datetime64[us]")
            many = isinstance(value, list | tuple)
            value = [_moment(v) for v in value] if many else _moment(value)
            value = np.array(value, dtype="datetime64[us]")
        keep &= OPS[op](values, value)
    if not keep.any():
        return {}
    # Don't fetch unrelated chunks (especially whole grid frames) or reread
    # the columns used by the time, platform and bounding-box predicates.
    index = np.flatnonzero(keep)
    result = {}
    for name in load:
        if name in loaded:
            result[name] = loaded[name][keep]
        elif (array := group.get(name)) is None:
            result[name] = _blank(schema[name], len(index))
        elif len(index) == len(time):
            result[name] = array[:]
        else:
            result[name] = array.oindex[index]
    return result


def _keys(rows, decl) -> np.ndarray:
    """The stored key, or that of a grid, whose batches carry none."""
    if "_key" in rows:
        return rows["_key"][:]
    return key_hash({name: rows[name][:] for name in decl.key}, decl.key)


def _find(stored: np.ndarray, keys: np.ndarray) -> np.ndarray:
    """The stored position of each key, -1 where there is none."""
    if not len(stored):
        return np.full(len(keys), -1)
    order = np.argsort(stored)
    at = order[np.minimum(np.searchsorted(stored, keys, sorter=order), len(stored) - 1)]
    return np.where(stored[at] == keys, at, -1)


def _differs(old: np.ndarray, new: np.ndarray) -> np.ndarray:
    """Which rows differ. Two missing numbers are the same."""
    differs = old != new
    if old.dtype.kind == "f":
        differs &= ~(np.isnan(old) & np.isnan(new))
    return differs.any(axis=tuple(range(1, differs.ndim)))


def _rank(version: np.ndarray) -> np.ndarray:
    """A version that can be compared. A missing one is older than any other."""
    if version.dtype.kind == "f":
        return np.where(np.isnan(version), -np.inf, version)
    return version


# Column types as kept in the `variables` attribute


def _schema(dataset) -> dict[str, dict]:
    return json.loads(dataset.attrs["variables"])


def _dtype(values: np.ndarray) -> str:
    return "string" if values.dtype.kind == "T" else values.dtype.name


def _meaning(fact: dict) -> str:
    units = fact["attrs"].get("units")
    return f"{fact['dtype']} in {units}" if units else fact["dtype"]


def _missing(fact: dict):
    """What stands for "not recorded". None for types that cannot say it."""
    if fact["attrs"].get("units") == EPOCH_UNITS:
        return OPEN
    return {"float64": np.nan, "string": ""}.get(fact["dtype"])


def _blank(fact: dict, shape) -> np.ndarray:
    dtype = "T" if fact["dtype"] == "string" else fact["dtype"]
    missing = _missing(fact)
    return np.full(shape, 0 if missing is None else missing, dtype=dtype)


# Times and partitions


def _moment(value) -> int:
    """Microseconds since 1970 from a datetime, datetime64 or ISO text."""
    stamp = pd.Timestamp(value)
    if stamp.tzinfo is not None:
        stamp = stamp.tz_convert(None)
    return int(stamp.to_datetime64().astype("datetime64[us]").astype("int64"))


def _text(micros: int) -> str:
    return f"{np.datetime64(int(micros), 'us')}Z"


def _datetime(text: str | None) -> datetime | None:
    return None if text is None else datetime.fromisoformat(text)


def _partitions(time: np.ndarray, decl: Dataset) -> np.ndarray:
    unit = {"day": "D", "month": "M"}[decl.partition]
    starts, which = np.unique(
        time.astype("datetime64[us]").astype(f"datetime64[{unit}]"), return_inverse=True
    )
    return np.datetime_as_string(starts)[which]


def by_partition(rows: dict, decl: Dataset) -> Iterator[tuple[str, dict]]:
    """Split stored rows into the partitions that `replace` takes."""
    names = _partitions(rows["time"], decl)
    for name in np.unique(names):
        yield str(name), {c: values[names == name] for c, values in rows.items()}


def _span(partition: str) -> tuple[int, int]:
    """The first microsecond of a partition, and of the next."""
    start = np.datetime64(partition)
    unit, _ = np.datetime_data(start)
    edges = np.array([start, start + np.timedelta64(1, unit)], dtype="datetime64[us]")
    return tuple(edges.astype("int64").tolist())
