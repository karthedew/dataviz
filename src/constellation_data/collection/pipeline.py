"""Collect every declared source on its own schedule.

    source.toml -> fetch -> decode -> contract check -> keyed upsert -> one commit

Each source succeeds or fails alone. A run commits all of its datasets or none,
and running it again changes nothing. The lake status says what is due,
blocked or failing, and is shared by every process. The history of attempts is the
dataset `_runs/attempts`.
"""

import json
import logging
import os
import re
import secrets
import shutil
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path
from random import uniform
from tempfile import TemporaryDirectory, gettempdir
from threading import Event

import numpy as np

from constellation_insights._paths import project_root
from constellation_insights.config import validate
from constellation_insights.config.declare import (
    Column,
    Dataset,
    DeclarationError,
    Source,
    duration,
    load,
    suggest,
)
from constellation_insights.config.platforms import narrow

from ..storage import lake
from ..storage.contract import build
from ..storage.lake import lock as _lock
from . import adapter_host, fetch
from .adapter_host import AdapterError
from .fetch import MB, Blocked, Client, FetchError, Granule, Missing, Object, OverBudget

ROOT = project_root()
WORKERS = 4
TICK = 2  # seconds between looks at what is due
LONGEST_BACKOFF = timedelta(hours=6)
FLUSH = timedelta(minutes=5)
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)
# Files reach a public bucket up to about two hours after the observation, and some
# are issued twice. A feed asked by time may list its rows much later.
LATE_FILES = timedelta(hours=3)
LATE_ROWS = DAY
# A longer stop is for `backfill`, so a restart never begins with a huge download.
CATCH_UP = DAY
# Seconds between the days of a backfill, so a provider never sees a burst. A day that
# failed is asked for again after a longer wait, and a refusal ends the backfill.
PAUSE = 20
RETRIES = (60, 180)
# How far back an adapter sees the datasets it names as context. Some feeds go back
# a month, and an adapter compares them with what is stored.
CONTEXT = timedelta(days=35)
# A reprocessed day of Landsat alone takes more than 20 pages of 200 scenes.
FOLLOW_ROUNDS = 60
# A file that cannot be read is tried this often, then left alone. It is forgotten
# once it is too old to be offered again.
TRIES = 3
FORGET = timedelta(days=2)

log = logging.getLogger(__name__)


class SourceError(ValueError):
    """The source is unknown, or its source.toml cannot be used like this."""


@dataclass(frozen=True)
class RunResult:
    run: str
    source: str
    started: datetime
    state: str = "ok"  # ok | failed | blocked | capped | busy
    error: str | None = None
    products_error: str | None = None  # the data is stored, a product is not
    seconds: float = 0
    bytes: int = 0
    # Every address asked, with its status, or None where no answer came.
    requests: tuple[tuple[str, int | None], ...] = ()
    added: int = 0
    revised: int = 0
    removed: int = 0  # rows the feed has withdrawn
    excluded: int = 0  # rows the source's `where` left out
    quarantined: int = 0
    rejects: tuple[dict, ...] = ()  # dataset, column, reason, rows, example
    waiting: int = 0  # files left for a later run to stay inside the byte caps
    warnings: tuple[str, ...] = ()  # stored, but something needs a look
    changed: tuple[str, ...] = ()  # ids of datasets with new or revised rows


_TEXT = ("run", "source", "state", "error", "products_error", "rejects")
_COUNTS = (
    *("requests", "added", "revised", "removed"),
    *("excluded", "quarantined", "waiting"),
)
ATTEMPTS = Dataset(
    id="_runs/attempts",
    title="Collection attempts",
    frame="space",
    key=("run",),
    primary="bytes",
    keep=lake.KEEP_HISTORY,
    sampling={"design": "complete"},
    license="Written by this installation",
    platforms={"Orbital": "Orbital"},
    columns={
        "time": Column(("time",)),
        "end": Column(("end",)),
        "platform": Column(const="Orbital"),
        **{name: Column((name,), type="string") for name in _TEXT},
        **{name: Column((name,), type="int64", units="1") for name in _COUNTS},
        "bytes": Column(("bytes",), type="int64", units="byte"),
    },
)


def run_once(
    source_id: str,
    *,
    now: datetime | None = None,
    window: tuple[datetime, datetime] | None = None,
    repair: bool = False,
) -> RunResult:
    """Collect one source now, whether it is due or not.

    A source that was refused is left alone until a day has passed. `window` asks
    for a past period through the requests that can, and leaves the schedule as is.
    It waits for a run under way, where a scheduled run gives up.
    """
    now = now or datetime.now(UTC)
    usable, stopped, errors = _sources()
    if source_id not in usable:
        raise SourceError(_why_not(source_id, usable, stopped, errors))
    source = usable[source_id]
    run = f"{source_id}-{now:%Y%m%dT%H%M%S}-{secrets.token_hex(3)}"
    result = RunResult(run, source_id, now)
    with _lock(f"{source_id}.run", wait=window is not None) as held:
        if not held:
            return replace(result, state="busy", error="it is already being collected")
        entry = _read_state()["sources"].get(source_id, {})
        if entry.get("state") == "blocked" and now < _time(entry["next"]):
            return replace(result, state="blocked", error=entry["error"])
        state = _begin(source, result, scheduled=window is None)
        used = _bytes_today(state, now).get(source_id, 0)
        result, memory = _attempt(source, result, entry, used, window, repair)
        _record(source, result, memory, scheduled=window is None)
    return result


def loop(stop: Event, publish: Callable[[], dict] | None = None) -> None:
    """Collect what is due until `stop` is set, then finish the runs under way.

    `publish` is called once in every hour, when the first runs that began in it have
    ended and stored something. If it fails, the next run that stores something leads
    to another attempt.
    """
    _sweep()
    running, told, flush = {}, set(), datetime.now(UTC)
    # The hours in which the newest data was asked for, and published.
    stored = asked = done = None
    with ThreadPoolExecutor(WORKERS) as pool:
        while not stop.is_set():
            for name, job in list(running.items()):
                if job.done():
                    del running[name]
                    if exc := job.exception():
                        log.error("%s stopped", name, exc_info=exc)
                    elif name == "publish":
                        done = asked if job.result() else done
                    elif name != "gc" and job.result().changed:
                        stored = _floor(job.result().started, HOUR)
            sources, stopped, errors = _sources()
            for problem in {*map(str, errors), *stopped.values()} - told:
                log.error("%s", problem)
                told.add(problem)
            now = datetime.now(UTC)
            if "gc" not in running and _read_state().get("cleaned") != str(now.date()):
                running["gc"] = pool.submit(gc)
            if publish and not running and done != stored == _floor(now, HOUR):
                asked, stored = stored, None
                running["publish"] = pool.submit(published, publish)
            for source_id in _due(sources, now):
                if len(running) < WORKERS and source_id not in running:
                    running[source_id] = pool.submit(_logged, source_id)
            if now >= flush and not _flushed(now):
                flush = now + FLUSH
            stop.wait(TICK)
    _flushed(datetime.now(UTC), wait=False)


def published(publish: Callable[[], dict]) -> bool:
    """Bring the pages up to date. The collection goes on if that fails."""
    try:
        log.info("published %s", json.dumps(publish()))
    except Exception:
        log.exception("The week could not be published")
        return False
    return True


def run_due(stop: Event, source_id: str | None = None) -> list[RunResult]:
    """Collect once what is due, or one source whether it is or not. For cron."""

    def collect(source_id):
        return None if stop.is_set() else _logged(source_id)

    _sweep()
    due = [source_id]
    if not source_id:
        sources, stopped, errors = _sources()
        for problem in [*errors, *stopped.values()]:
            log.error("%s", problem)
        due = _due(sources, datetime.now(UTC))
    with ThreadPoolExecutor(WORKERS) as pool:
        results = [result for result in pool.map(collect, due) if result]
    _flushed(datetime.now(UTC), wait=False)
    return results


def backfill(
    source_id: str, start: datetime, end: datetime, stop: Event | None = None
) -> Iterator[RunResult]:
    """Collect a past period day by day, within the same daily byte cap."""
    if start.tzinfo is None or end.tzinfo is None or end <= start:
        raise SourceError("Backfill requires an increasing UTC interval")
    start, end = start.astimezone(UTC), end.astimezone(UTC)
    stop = stop or Event()
    usable, stopped, errors = _sources()
    if source_id not in usable:
        raise SourceError(_why_not(source_id, usable, stopped, errors))
    if not any(fetch.dated(request) for request in usable[source_id].requests):
        raise SourceError(
            f"sources/{source_id}/source.toml: no request uses {{since}}, {{until}}, "
            "{day} or {hour}, so the feed only offers current data"
        )
    while start < end:
        until = min(start + DAY, end)
        for wait in (*RETRIES, None):
            result = run_once(source_id, window=(start, until))
            _flushed(datetime.now(UTC), wait=False)
            if result.state != "failed" or wait is None:
                break
            log.warning("%s: %s. Trying again in %s s", source_id, result.error, wait)
            if stop.wait(wait):
                break
        yield result
        if result.state != "ok":
            return
        if not result.waiting:
            start = until
        if start < end and stop.wait(PAUSE):
            return


def repair(source_id: str, end: datetime, hours: int = 24) -> RunResult:
    """Recheck a rolling feed and/or a bounded window of dated requests.

    Unlike backfill, make just one pass per source. The operator can see what
    remains in `waiting` without one large archive monopolizing the writer.
    """
    if end.tzinfo is None or not 1 <= hours <= 24:
        raise SourceError("Repair needs an aware end and 1 to 24 hours")
    end = end.astimezone(UTC)
    result = run_once(source_id, window=(end - hours * HOUR, end), repair=True)
    _flushed(datetime.now(UTC), wait=False)
    return result


def plan() -> list[dict]:
    """The most each source may download in a day, from its declaration alone."""
    return [
        {
            "source": source.id,
            "title": source.title,
            "dated": any(fetch.dated(r) for r in source.requests),
            "every_s": source.every.total_seconds(),
            "max_mb_per_run": source.max_mb_per_run,
            "max_mb_per_day": min(
                source.max_mb_per_day, source.max_mb_per_run * (DAY / source.every)
            ),
            "hosts": list(source.hosts),
        }
        for source in _sources()[0].values()
    ]


def status() -> list[dict]:
    """The last attempt of every declared source, and when the next one is due."""
    state = _read_state()
    used = _bytes_today(state, datetime.now(UTC))
    _, stopped, _ = _sources()
    return [
        {
            "source": source.id,
            "title": source.title,
            "state": "never",
            "bytes_today": used.get(source.id, 0),
            "max_mb_per_day": source.max_mb_per_day,
            **{
                key: value
                for key, value in state["sources"].get(source.id, {}).items()
                if key not in ("validators", "running")
            },
            **(
                {"state": "stopped", "error": stopped[source.id]}
                if source.id in stopped
                else {}
            ),
        }
        for source in load(ROOT)[0].sources.values()
    ]


def gc(now: datetime | None = None, *, dry_run: bool = False) -> dict[str, dict]:
    """Preview or apply archive and atlas retention at a common UTC cutoff."""
    from ..publishing.jobs import maintain_atlas

    now = (now or datetime.now(UTC)).astimezone(UTC)
    declarations, errors = load(ROOT)
    if errors:
        return {"declarations": {"error": "\n".join(map(str, errors))}}
    owners = {s.id: s.datasets for s in declarations.sources.values()}
    owners["_runs"] = {"attempts": ATTEMPTS}
    root = lake.Lake().path
    if root is None:
        if not declarations.datasets or any(
            d.keep != lake.KEEP_HISTORY for d in declarations.datasets.values()
        ):
            return {
                "declarations": {
                    "error": "Remote maintenance requires 365d for each source dataset"
                }
            }
        owners["_state"] = {}
        owners |= {f"derived.{name}": {} for name in declarations.products}
    else:
        owners |= {path.name: {} for path in root.glob("derived.*")}
    results = {}
    for owner, decls in owners.items():
        try:
            results[owner] = lake.maintain(owner, decls, now, dry_run=dry_run)
        except Exception as exc:  # the others still need their space back
            log.exception("%s could not be cleaned", owner)
            results[owner] = {"error": f"{type(exc).__name__}: {exc}"}
    try:
        results["_atlas"] = maintain_atlas(now, dry_run=dry_run)
    except Exception as exc:
        log.exception("Atlas maintenance failed")
        results["_atlas"] = {"error": f"{type(exc).__name__}: {exc}"}
    if not dry_run:
        with _state() as state:
            state["cleaned"] = str(now.date())
    return results


# One attempt


@dataclass(frozen=True)
class _File:
    """A downloaded file for the adapter. `record` is its row in the ledger."""

    path: Path | None  # None when it could not be downloaded
    meta: dict
    ledger: str | None = None
    record: dict = field(default_factory=dict)


@dataclass
class _Haul:
    """What a run has gathered, before anything is stored."""

    tables: dict[str, list[dict]] = field(default_factory=dict)
    rejects: list[dict] = field(default_factory=list)
    excluded: int = 0
    waiting: int = 0
    read: int = 0  # files from a bucket
    broken: list[tuple[_File, str, str]] = field(default_factory=list)
    validators: dict[str, list] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def add(self, source: Source, short: str, table: dict, fixed: dict):
        columns, excluded = fetch.select(source.datasets[short], table, fixed)
        self.excluded += excluded
        if len(columns["time"]):
            self.tables.setdefault(short, []).append(columns)


def _attempt(source, result, entry, used, window, repair) -> tuple[RunResult, dict]:
    """Fetch, decode, check and commit. Also returns what to remember next time."""
    day_left = int(source.max_mb_per_day * MB) - used
    if day_left <= 0:
        problem = f"max_mb_per_day = {source.max_mb_per_day:g} is used up until 00:00Z"
        return replace(result, state="capped", error=problem), {}
    clock, memory, haul = datetime.now(UTC), {}, _Haul()
    with TemporaryDirectory(prefix=f"orbital-{os.getpid()}-") as work:
        client = Client(
            source.hosts,
            Path(work),
            budget=min(int(source.max_mb_per_run * MB), day_left),
            timeout=source.timeout,
        )
        try:
            _collect(
                source, client, Path(work), result.started, entry, window, haul, repair
            )
            result = _store(source, haul, result, window)
            memory["validators"] = haul.validators
            if not haul.waiting:
                memory["through"] = result.started.isoformat()
        except Blocked as exc:
            result = replace(result, state="blocked", error=str(exc))
        except (FetchError, AdapterError, ValueError) as exc:
            result = replace(result, state="failed", error=str(exc))
        except Exception as exc:
            log.exception("%s failed", source.id)
            problem = f"{type(exc).__name__}: {exc}"
            result = replace(result, state="failed", error=problem)
        finally:
            client.close()
    memory["unreadable"] = _unreadable(entry, haul, result.started)
    return replace(
        result,
        seconds=(datetime.now(UTC) - clock).total_seconds(),
        bytes=client.bytes,
        requests=tuple(client.requests),
    ), memory


def _collect(source, client, work, now, entry, window, haul, repair) -> None:
    files, offered = [], []
    tries = {url: t["tries"] for url, t in entry.get("unreadable", {}).items()}
    hopeless = {url for url, n in tries.items() if n >= TRIES and not window}
    for request in source.requests:
        dated = fetch.dated(request)
        if window and not dated and not repair:
            continue
        since, until = (
            window if window and dated else (_since(request, entry, now), now)
        )
        if not request.bucket:
            known = {} if window else entry.get("validators", {})
            files += _urls(source, request, client, haul, since, until, known)
            continue
        ledger = request.dataset or _ledger(source)
        listed, known = _list(source, request, ledger, client, since, until)
        if window:
            listed = [pair for pair in listed if since <= pair[1].start < until]
        if request.format == "file":
            listed = [pair for pair in listed if pair[0].url not in hopeless]
            chosen = _choose(request, listed, known, since, until)
            offered += [(*pair, request, ledger) for pair in chosen]
        elif listed:
            records = [_record_of(*pair) for pair in listed]
            table = {c: np.array([r[c] for r in records]) for c in records[0]}
            haul.add(source, ledger, table, request.set)
    files += _download(client, haul, offered, tries)
    if files:
        _decode(
            source,
            client,
            work,
            files,
            haul,
            window[0] if window and not repair else now,
        )
    _set_aside(haul, tries)


def _set_aside(haul, tries) -> None:
    """Count the files that could not be read. One bad file does not stop the others,
    but when every file is bad and one of them is new, the format may have changed."""
    if not haul.broken:
        return
    if not haul.read and any(f.meta["url"] not in tries for f, *_ in haul.broken):
        file, reason, error = haul.broken[0]
        raise AdapterError(f"{file.meta['url']}: {reason}: {error}")
    for why in dict.fromkeys(reason for _, reason, _ in haul.broken):
        bad = [(file, error) for file, reason, error in haul.broken if reason == why]
        file, error = bad[0]
        example = f"{file.meta['object']}: {error}"
        facts = {"dataset": file.ledger, "column": "object", "reason": why}
        haul.rejects.append({**facts, "rows": len(bad), "example": example})


def _unreadable(entry, haul, now) -> dict[str, dict]:
    """Files that failed lately, by address, and how often."""
    found = {
        url: facts
        for url, facts in entry.get("unreadable", {}).items()
        if now - _time(facts["last"]) < FORGET
    }
    for file, *_ in haul.broken:
        tries = found.get(file.meta["url"], {"tries": 0})["tries"] + 1
        found[file.meta["url"]] = {"tries": tries, "last": now.isoformat()}
    return found


def _store(source, haul, result, window) -> RunResult:
    batches, whole, warnings = {}, set(), haul.warnings
    for short, pieces in haul.tables.items():
        decl = source.datasets[short]
        columns = {c: np.concatenate([p[c] for p in pieces]) for c in pieces[0]}
        stored, rejects = build(decl, columns)
        haul.rejects += [{"dataset": short, **asdict(reject)} for reject in rejects]
        if len(stored["time"]):
            batches[short] = stored
        else:
            warnings.append(f"none of the rows of {decl.id} could be used")
        # A partial replay is never evidence of withdrawal, even on a source
        # that normally supplies its entire catalog.
        if not window and decl.unlisted == "remove" and not rejects:
            whole.add(short)
    result = replace(
        result,
        excluded=haul.excluded,
        waiting=haul.waiting,
        quarantined=sum(reject["rows"] for reject in haul.rejects),
        rejects=tuple(haul.rejects),
        warnings=tuple(warnings),
    )
    if not batches:
        return result
    meta = {"run": result.run, "quarantined": result.quarantined}
    if window:
        meta["window"] = [stamp.isoformat() for stamp in window]
    written = lake.write(source.id, batches, source.datasets, meta=meta, whole=whole)
    return replace(
        result,
        added=written.added,
        revised=written.revised,
        removed=written.removed,
        changed=tuple(sorted(written.changed)),
        products_error=_derive(set(written.changed), result.started),
    )


def _derive(changed, now) -> str | None:
    """Update the products that read what changed. Their failure is their own."""
    if not changed:
        return None
    if not find_spec("constellation_data.derive"):
        pending = set(changed)
        affected = set()
        products = load(ROOT)[0].products
        while True:
            downstream = {
                id
                for id, product in products.items()
                if id not in affected
                and any(
                    source in pending
                    for alternatives in product.inputs.values()
                    for source in alternatives
                )
            }
            if not downstream:
                break
            affected.update(downstream)
            pending.update(f"derived/{id}" for id in downstream)
        if affected:
            return (
                "Derived products could not be updated because no materialization "
                f"engine is installed: {', '.join(sorted(affected))}. "
                "Source data was committed."
            )
        return None
    try:
        from ..derive import materialize

        materialize(changed, now=now)
    except Exception as exc:
        log.exception("Products of %s failed", sorted(changed))
        return f"{type(exc).__name__}: {exc}"
    return None


def _since(request, entry, now) -> datetime:
    """Look back far enough for late data, and over a short stop of the pipeline."""
    through = _time(entry["through"]) if "through" in entry else now
    late = LATE_FILES if request.bucket else LATE_ROWS
    return max(min(through, now), now - CATCH_UP) - late


def _urls(source, request, client, haul, since, until, known) -> list[_File]:
    """Read what needs no adapter, and return the rest as files for it."""
    built_in = request.dataset is not None and request.format != "file"
    # What an adapter makes of a file may also depend on the time. And where nothing
    # is stored, "not modified" would leave the dataset empty.
    if not built_in or not lake.Lake().info(f"{source.id}/{request.dataset}"):
        known = {}
    # A change to the declaration can ask for more of a file that did not change.
    asks = repr((request, source.datasets.get(request.dataset)))
    asks = sha256(asks.encode()).hexdigest()[:16]
    files, asked, lost = [], 0, []
    for template in request.urls:
        for url, values in fetch.expand(template, request, since, until):
            asked += 1
            etag, modified, before = known.get(url, (None, None, asks))
            if before != asks:
                etag = modified = None
            try:
                response = client.get(url, etag=etag, modified=modified)
            except Missing as exc:
                lost.append(exc)
                continue
            fixed = request.set | values
            if not built_in:
                if response.path is None:
                    continue
                times = {"start": since, "end": until, "created": response.created}
                meta = {"url": url, "object": None, "set": fixed, **times}
                files.append(_File(response.path, meta))
                continue
            haul.validators[url] = [
                response.etag or etag,
                response.modified or modified,
                asks,
            ]
            if response.path is None:
                continue
            body = response.path.read_bytes()
            try:
                table = fetch.read(request, body, source.datasets[request.dataset])
                haul.add(source, request.dataset, table, fixed)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{url}: {exc}") from exc
    # A catalog forgets a satellite that came down. The others still need their data.
    if lost and (not request.each or len(lost) == asked):
        raise lost[0]
    haul.warnings += map(str, lost)
    return files


def _ledger(source) -> str:
    """The dataset that remembers which files were read."""
    named = {d.sampling.get("ledger") for d in source.datasets.values()} - {None}
    if len(named) != 1:
        raise SourceError(
            f"sources/{source.id}/source.toml: a file request needs one ledger. Set "
            "dataset in the request, or sampling.ledger in the dataset it fills"
        )
    return named.pop()


def _list(source, request, ledger, client, since, until):
    """Files in the window with the times in their names, and the keys already read."""
    through = until
    if request.limit:
        # A file read earlier in the same interval still counts towards the limit.
        interval = duration(request.limit["per"])
        since = _floor(since, interval)
        through = _floor(until, interval) + interval
    # Twin satellites use the same folder names, each in its own bucket.
    platform = source.datasets[ledger].platforms.get(request.set.get("platform"))
    recent = lake.inventory(source.id, ledger, since, platform, end=through)
    known, listed, others = {}, [], 0
    for prefix, _ in fetch.expand(request.prefix, request, since, until):
        here = {key: stamp for key, stamp in recent.items() if key.startswith(prefix)}
        known |= here
        stems = {fetch.granule(request.names, key).stem for key in here}
        after = None
        if len(stems) == 1:  # keys sort by time only within one kind of file
            after = fetch.first_key(request.names, stems.pop(), since)
        for found in client.list(request.bucket, prefix, after):
            if times := fetch.granule(request.names, found.key):
                listed.append((found, times))
            else:
                others += 1
    if others and not listed:
        raise FetchError(
            f"no file under {request.prefix} in {request.bucket} is named like "
            f"{request.names}, but {others} other files are there"
        )
    return listed, known


def _choose(request, listed, known, since, until) -> list[tuple[Object, Granule]]:
    """Files to download: the newest issue of each granule, unless it was read."""
    newest = {}
    for found, times in listed:
        key = (times.start, times.stem)
        if not since <= times.start < until or not _in(request.minutes, times.start):
            continue
        if key not in newest or times.created > newest[key][1].created:
            newest[key] = (found, times)
    chosen = list(newest.values())
    if request.limit:
        read = (fetch.granule(request.names, key) for key in known)
        read = {(times.start, times.stem) for times in read}
        intervals = {}
        # Granules already read come first, so a full interval stays full. One that
        # was issued again is read again.
        for key in sorted(newest.keys() | read, key=lambda key: (key not in read, key)):
            interval = _floor(key[0], duration(request.limit["per"]))
            intervals.setdefault(interval, []).append(newest.get(key))
        count = request.limit["count"]
        chosen = [pair for kept in intervals.values() for pair in kept[:count] if pair]
    # An in-place replacement still occupies the same sampling slot. Refresh
    # it when LastModified advances even though the object key stayed the same.
    return [
        (found, times)
        for found, times in chosen
        if found.key not in known
        or (
            known[found.key] is not None
            and np.datetime64(found.received.replace(tzinfo=None)) > known[found.key]
        )
    ]


def _in(minutes, start) -> bool:
    """Whether a file starts in minutes such as ["45", "05"), past the full hour."""
    if not minutes:
        return True
    first, last = map(int, minutes)
    if first < last:
        return first <= start.minute < last
    return start.minute >= first or start.minute < last


def _floor(moment, step) -> datetime:
    return moment - (moment - datetime(1970, 1, 1, tzinfo=UTC)) % step


def _download(client, haul, offered, tries) -> list[_File]:
    """Download the newest files that fit in the budget. The others can wait."""
    offered.sort(key=lambda offer: offer[1].start, reverse=True)
    # A file that failed before may crash the decoder again, so it goes last.
    offered.sort(key=lambda offer: offer[0].url in tries)
    sizes = np.cumsum([found.bytes for found, *_ in offered])
    fit = int((sizes <= client.left).sum())
    haul.waiting = len(offered) - fit
    if offered and not fit:
        raise OverBudget(
            f"{offered[0][0].url} has {sizes[0] / MB:.1f} MB and only "
            f"{client.left / MB:.1f} MB are left for this run. Raise max_mb_per_run or "
            "max_mb_per_day in source.toml"
        )
    files = []
    for found, times, request, ledger in offered[:fit]:
        meta = {
            "url": found.url,
            "object": found.key,
            "set": request.set,
            **asdict(times),
            "received": found.received,
            "bytes": found.bytes,
        }
        file = _File(None, meta, ledger, _record_of(found, times))
        try:
            files.append(replace(file, path=client.get(found.url).path))
        except Missing as exc:
            haul.broken.append((file, "file is listed but missing", str(exc)))
    return files


def _record_of(found, times) -> dict:
    """A file's standard ledger columns. Platform and product come from `set`."""
    moments = {"time": times.start, "end": times.end, "created": times.created}
    moments["received"] = found.received
    return {
        **{
            name: np.datetime64(moment.replace(tzinfo=None), "us")
            for name, moment in moments.items()
        },
        "object": found.key,
        "bytes": found.bytes,
        "latency_s": (found.received - times.end).total_seconds(),
    }


def _decode(source, client, work, files, haul, moment) -> None:
    """Run the adapter, then again on whatever its `follow` asked for."""
    name = f"sources/{source.id}/adapter.py"
    context = _context(source, moment)
    for round in range(FOLLOW_ROUNDS):
        folder = work / f"decode{round}"
        folder.mkdir()
        results = adapter_host.decode(
            source.adapter,
            [(file.path, file.meta) for file in files],
            folder,
            parameters=source.parameters,
            context=context,
            timeout=source.timeout,
        )
        wanted = {}
        for file, result in zip(files, results):
            if result is None:
                haul.waiting += 1
                continue
            if result.error:
                # A feed with a fixed address has changed, which needs attention.
                if not file.ledger:
                    raise AdapterError(f"{name}: {file.meta['url']}: {result.error}")
                reason = "file could not be decoded"
                haul.broken.append((file, reason, result.error))
                continue
            if file.ledger:
                haul.read += 1
                own = result.tables.get(file.ledger, {})
                n = max(map(len, own.values()), default=1)
                base = {c: np.full(n, value) for c, value in file.record.items()}
                result.tables[file.ledger] = base | own
            for short, table in result.tables.items():
                if short not in source.datasets:
                    problem = f"decode returned {short!r}"
                    raise AdapterError(
                        f"{name}: {problem}, {suggest(short, source.datasets)}"
                    )
                haul.add(source, short, table, file.meta["set"])
            for link in result.follow:
                fixed = file.meta["set"] | link.get("set", {})
                wanted.setdefault(link["url"], file.meta | {"set": fixed})
        asked = {url for url, _ in client.requests}
        files = []
        for url in [url for url in wanted if url not in asked]:
            response = client.get(url)
            if response.path is None:
                continue
            own = {"url": url, "object": None, "created": response.created}
            files.append(_File(response.path, wanted[url] | own))
        if not files:
            return
    raise AdapterError(f"{name}: follow() wants more after {FOLLOW_ROUNDS} rounds")


def _context(source, moment) -> dict[str, dict]:
    """Rows around the run for the datasets an adapter asked for, if collected."""
    reader = lake.Lake()
    context = {}
    for id in source.context:
        context[id] = {}
        if reader.info(id):
            rows = reader.read(id, start=moment - CONTEXT)
            context[id] = {name: var.values for name, var in rows.variables.items()}
    return context


# Schedule and history


def _sources() -> tuple[dict[str, Source], dict[str, str], list[DeclarationError]]:
    """The sources that may run, why others may not, and the errors in the files.

    Requests for platforms that are switched off are already left out.
    """
    decls, errors = load(ROOT)
    usable, stopped = {}, {}
    for id, source in decls.sources.items():
        problems = validate.refusals(source, ROOT)
        source, unclear = narrow(source)
        if problems + unclear:
            stopped[id] = "\n".join(map(str, problems + unclear))
        elif not source.requests:
            stopped[id] = (
                f"sources/{id}/source.toml: all its platforms are switched off"
            )
        else:
            usable[id] = source
    return usable, stopped, errors


def _why_not(source_id, usable, stopped, errors) -> str:
    if source_id in stopped:
        return stopped[source_id]
    file = f"sources/{source_id}/source.toml"
    if problems := [str(error) for error in errors if error.file == file]:
        return "\n".join(problems)
    return f"no {file}, {suggest(source_id, usable.keys() | stopped.keys())}"


def _due(sources: dict[str, Source], now) -> list[str]:
    """Sources whose time has come, the longest waiting first."""
    entries = _read_state()["sources"]
    waiting = {id: entries.get(id, {}).get("next", "") for id in sources}
    due = [id for id, next in waiting.items() if not next or _time(next) <= now]
    return sorted(due, key=waiting.get)


def _logged(source_id) -> RunResult:
    result = run_once(source_id)
    fine = result.state in ("ok", "busy") and not result.warnings
    level = logging.INFO if fine else logging.WARNING
    notes = [note for note in (result.error, *result.warnings) if note]
    log.log(
        level,
        "%s %s: %d added, %d revised, %d removed, %d quarantined, %.2f MB in %.1f s%s",
        source_id,
        result.state,
        result.added,
        result.revised,
        result.removed,
        result.quarantined,
        result.bytes / MB,
        result.seconds,
        "".join(f". {note}" for note in notes),
    )
    return result


def _row(result) -> dict:
    """An attempt as it goes into the history."""
    row = asdict(result) | {
        "time": result.started.isoformat(),
        "end": (result.started + timedelta(seconds=result.seconds)).isoformat(),
        "requests": len(result.requests),
        "rejects": json.dumps(result.rejects),
    }
    return {name: row[name] for name in _PENDING}


def _begin(source, result, *, scheduled) -> dict:
    """Note a run before its first request, so that a process that is killed and
    started again does not repeat it at once."""
    killed = replace(
        result, state="failed", error="the process ended before the run did"
    )
    with _state() as state:
        entry = state["sources"].setdefault(source.id, {})
        if "running" in entry:
            state["pending"].append(entry["running"])
        entry["running"] = _row(killed)
        if scheduled:
            wait = min(source.every, LONGEST_BACKOFF)
            entry["next"] = (result.started + wait).isoformat()
    return state


def _record(source, result, memory, *, scheduled) -> None:
    row = _row(result)
    with _state() as state:
        state["pending"].append(row)
        entry = state["sources"][source.id]
        del entry["running"]
        entry["unreadable"] = memory.get("unreadable", entry.get("unreadable", {}))
        if not scheduled and result.state != "blocked":
            return
        failures = entry.get("failures", 0) + 1 if result.state == "failed" else 0
        due = {
            "ok": result.started + source.every,
            "failed": result.started + _backoff(source.every, failures),
            "blocked": result.started + DAY,
            "capped": _floor(result.started, DAY) + DAY,
        }[result.state]
        entry |= {name: row[name] for name in _PENDING if name not in ("time", "end")}
        entry |= memory | {
            "rejects": list(result.rejects),
            "warnings": list(result.warnings),
            "last_attempt": row["time"],
            "failures": failures,
            "next": due.isoformat(),
        }
        if result.state == "ok":
            entry["last_success"] = row["time"]


_PENDING = tuple(name for name, column in ATTEMPTS.columns.items() if column.from_)


def _backoff(every, failures) -> timedelta:
    wait = min(every * 2 ** min(failures, 20), LONGEST_BACKOFF)
    return wait * uniform(0.8, 1.2)


def _flushed(now, *, wait=True) -> bool:
    """Commit the buffered attempts. If that fails they stay in status.json, because
    the history must not stop the collection."""
    try:
        _flush(now, wait=wait)
    except Exception:
        log.exception("The history of attempts could not be stored")
        return False
    return True


def _flush(now, *, wait=True) -> None:
    """Commit the buffered attempts, at most every few minutes unless told to."""
    state = _read_state()
    flushed = state["flushed"]
    if not state["pending"]:
        return
    if wait and flushed and now - _time(flushed) < FLUSH:
        return
    with _state() as state:
        pending = state["pending"]
        if not pending:
            return
        columns = {name: [row[name] for row in pending] for name in _PENDING}
        batch, decls = {"attempts": build(ATTEMPTS, columns)[0]}, {"attempts": ATTEMPTS}
        try:
            lake.write("_runs", batch, decls, meta={"run": "log"})
        except lake.LakeError:
            _convert_history()
            lake.write("_runs", batch, decls, meta={"run": "log"})
        state |= {"pending": [], "flushed": now.isoformat()}


def _convert_history() -> None:
    """Rewrite the stored attempts after this module changed their columns."""
    old = lake.Lake().read(ATTEMPTS.id)
    rows = old.sizes["obs"]
    columns = {
        name: old[name].values
        if name in old
        else np.full(rows, "" if ATTEMPTS.columns[name].type == "string" else 0, "O")
        for name in _PENDING
    }
    parts = dict(lake.by_partition(build(ATTEMPTS, columns)[0], ATTEMPTS))
    lake.replace("_runs", "attempts", parts, ATTEMPTS, meta={"run": "log"})


def _bytes_today(state, now) -> dict[str, int]:
    """What each source has downloaded since midnight UTC."""
    today = _floor(now, DAY)
    used = {}
    reader = lake.Lake()
    if reader.info(ATTEMPTS.id):
        rows = reader.read(ATTEMPTS.id, start=today, columns=["source", "bytes"])
        for source_id, size in zip(rows["source"].values, rows["bytes"].values):
            used[str(source_id)] = used.get(str(source_id), 0) + int(size)
    for row in state["pending"]:
        if _time(row["time"]) >= today:
            used[row["source"]] = used.get(row["source"], 0) + row["bytes"]
    return used


def _sweep() -> None:
    """Delete the working folders of runs whose process was killed."""
    for path in Path(gettempdir()).glob("orbital-*"):
        owner = re.match(r"orbital-(\d+)-", path.name)
        if owner and not _is_alive(int(owner[1])):
            shutil.rmtree(path, ignore_errors=True)


def _is_alive(process) -> bool:
    try:
        os.kill(process, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _read_state() -> dict:
    return lake.Lake().status() or {"sources": {}, "pending": [], "flushed": None}


@contextmanager
def _state() -> Iterator[dict]:
    """Change the shared state. Nothing is written if the change fails."""
    with lake.edit_status() as state:
        if not state:
            state.update(sources={}, pending=[], flushed=None)
        yield state


def _time(text: str) -> datetime:
    return datetime.fromisoformat(text)
