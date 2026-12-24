"""The only module that opens a network connection to collect data.

Every request is an anonymous GET over HTTPS to a host the source declares. No
credentials are read, sent or asked for, so a paid or login-gated file can only
be refused. Bodies go to disk, and the byte budget covers everything received.

The second half turns a body into columns under their stored names, ready for
`contract.build`.
"""

import csv
import io
import json
import logging
import re
import socket
import time
import zlib
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from http.client import HTTPException, HTTPSConnection
from itertools import product
from pathlib import Path
from string import Formatter
from threading import Event, Thread
from urllib.parse import quote, urlencode, urljoin, urlsplit
from xml.etree import ElementTree

import numpy as np
import pandas as pd

from constellation_insights.config.declare import Dataset, Request, Source, suggest

USER_AGENT = "orbital-notebooks/0.1"
REDIRECTS = 5
MB = 1_000_000

log = logging.getLogger(__name__)


class FetchError(RuntimeError):
    """The request failed. It may work later."""


class Blocked(FetchError):
    """The provider refuses anonymous reads, or wants to charge for them."""


class Missing(FetchError):
    """Nothing is at this address, although a listing may still name it."""


class OverBudget(FetchError):
    """The body is larger than what the source may still download."""


@dataclass(frozen=True)
class Response:
    url: str  # after redirects
    path: Path | None  # None when nothing changed, or the server has no data
    etag: str | None
    modified: str | None  # the Last-Modified header as sent

    @property
    def created(self) -> datetime | None:
        return parsedate_to_datetime(self.modified) if self.modified else None


@dataclass(frozen=True)
class Object:
    """One file in a public bucket, as its listing describes it."""

    key: str
    url: str
    bytes: int
    received: datetime  # when it was published


class Client:
    """Download into `folder` until `budget` bytes have been received."""

    def __init__(
        self, hosts: tuple[str, ...], folder: Path, *, budget: int, timeout: timedelta
    ):
        self.hosts = hosts
        self.folder = folder
        self.budget = budget
        self.timeout = timeout.total_seconds()
        self.bytes = 0
        # Every address asked, with the status, or None if no answer came.
        self.requests: list[tuple[str, int | None]] = []
        self._connections = {}
        self._socket = None  # of the request under way

    @property
    def left(self) -> int:
        return self.budget - self.bytes

    def get(self, url: str, *, etag=None, modified=None) -> Response:
        headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"}
        if etag:
            headers["If-None-Match"] = etag
        if modified:
            headers["If-Modified-Since"] = modified
        deadline = time.monotonic() + self.timeout
        try:
            with self._hang_up_after(self.timeout):
                for _ in range(REDIRECTS + 1):
                    connection, reply = self._ask(url, headers, deadline)
                    log.info("GET %s %s", url, reply.status)
                    if "x-amz-request-charged" in reply.headers:
                        connection.close()
                        raise Blocked(f"{url} charges for requests")
                    location = reply.headers["Location"]
                    if reply.status not in (301, 302, 303, 307, 308) or not location:
                        break
                    connection.close()
                    url = urljoin(url, location)
                else:
                    raise FetchError(f"{url} redirects more than {REDIRECTS} times")
                try:
                    return self._accept(url, reply, deadline)
                except BaseException:
                    # The rest of the body would be read as the next answer.
                    connection.close()
                    raise
        except (OSError, HTTPException) as exc:
            if time.monotonic() > deadline:
                raise self._late(url) from exc
            raise FetchError(f"{url}: {type(exc).__name__} {exc}".rstrip()) from exc

    def list(self, bucket: str, prefix: str, after: str | None = None) -> list[Object]:
        """Every object under `prefix`, or only those whose key sorts past `after`."""
        home = f"https://{bucket}.s3.amazonaws.com/"
        query = {"list-type": "2", "prefix": prefix}
        if after:
            query["start-after"] = after
        objects = []
        while True:
            page = ElementTree.parse(self.get(f"{home}?{urlencode(query)}").path)
            for item in page.findall("{*}Contents"):
                key = item.findtext("{*}Key")
                objects.append(
                    Object(
                        key=key,
                        url=home + quote(key),
                        bytes=int(item.findtext("{*}Size")),
                        received=datetime.fromisoformat(
                            item.findtext("{*}LastModified")
                        ),
                    )
                )
            if page.findtext("{*}IsTruncated") != "true":
                return objects
            query["continuation-token"] = page.findtext("{*}NextContinuationToken")

    def close(self):
        for connection in self._connections.values():
            connection.close()

    def _ask(self, url, headers, deadline):
        parts = urlsplit(url)
        if parts.scheme != "https" or "@" in parts.netloc or parts.port not in _PORTS:
            raise FetchError(f"{url} is not a plain HTTPS address")
        host = parts.hostname
        if host not in self.hosts:
            raise FetchError(
                f"{url} is on {host}, which source.toml does not list in hosts"
            )
        if host not in self._connections:
            self._connections[host] = HTTPSConnection(host, timeout=self.timeout)
        connection = self._connections[host]
        target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        self.requests.append((url, None))
        for last in (False, True):
            try:
                if connection.sock is None:
                    connection.connect()
                self._socket = connection.sock
                connection.request("GET", target, headers=headers)
                reply = connection.getresponse()
                self.requests[-1] = (url, reply.status)
                return connection, reply
            except ConnectionError:
                # The server may have closed a connection kept from an earlier file.
                connection.close()
                if last or time.monotonic() > deadline:
                    raise

    @contextmanager
    def _hang_up_after(self, seconds):
        """Cut the connection when time is up. A socket's own timeout starts again
        with every byte, so a slow server could hold a worker for hours."""
        done = Event()

        def watch():
            if done.wait(seconds):
                return
            # Again and again, in case it is only now being opened.
            while not done.wait(0.1):
                known = [self._socket, *(c.sock for c in [*self._connections.values()])]
                for sock in filter(None, known):
                    with suppress(OSError):
                        socket.socket.shutdown(sock, socket.SHUT_RDWR)

        self._socket = None
        Thread(target=watch, daemon=True).start()
        try:
            yield
        finally:
            done.set()

    def _late(self, url):
        return FetchError(f"{url} took longer than {self.timeout:.0f} s")

    def _accept(self, url, reply, deadline):
        if reply.status in (401, 402, 403):
            raise Blocked(f"{url} answered {reply.status} to an anonymous request")
        etag, modified = reply.headers["ETag"], reply.headers["Last-Modified"]
        if reply.status in (204, 304):
            reply.read()
            return Response(url, None, etag, modified)
        if reply.status in (404, 410):
            raise Missing(f"{url} answered {reply.status}")
        if reply.status != 200:
            raise FetchError(f"{url} answered {reply.status}")
        return Response(url, self._save(url, reply, deadline), etag, modified)

    def _save(self, url, reply, deadline):
        packing = reply.headers.get("Content-Encoding", "identity")
        if packing not in ("identity", "gzip"):
            raise FetchError(f"{url} is packed as {packing}, which was not asked for")
        unpack = zlib.decompressobj(wbits=31) if packing == "gzip" else None
        over = OverBudget(
            f"{url} is larger than the {self.left / MB:.1f} MB left for this run. "
            "Raise max_mb_per_run or max_mb_per_day in source.toml"
        )
        if reply.length and reply.length > self.left:
            raise over
        path = self.folder / f"{len(self.requests):05}"
        size = 0
        with path.open("wb") as file:
            while block := reply.read1(1 << 16):
                self.bytes += len(block)
                if unpack:
                    # One byte more than allowed is enough to tell.
                    block = unpack.decompress(block, self.budget - size + 1)
                size += len(block)
                if self.left < 0 or size > self.budget:
                    raise over
                file.write(block)
        # A connection cut for being late looks like the end of the body.
        if time.monotonic() > deadline:
            raise self._late(url)
        # read1 ends quietly when the connection drops, so count what is missing.
        whole = not unpack or not size or (unpack.eof and not unpack.unused_data)
        if reply.length or not whole:
            raise FetchError(f"{url} ended before the whole body arrived")
        return path


_PORTS = (None, 443)


# Addresses and file names


class _Moment(datetime):
    """A time that reads as ISO 8601 in UTC unless the template says otherwise."""

    def __format__(self, spec):
        return super().__format__(spec or "%Y-%m-%dT%H:%M:%SZ")


def expand(
    template: str, request: Request, since: datetime, until: datetime
) -> Iterator[tuple[str, dict[str, str]]]:
    """Fill in every placeholder. Yields each text once, with its `each` values."""
    used = {name for _, name, _, _ in Formatter().parse(template)}
    times = [{}]
    if used & {"day", "hour"}:
        first = since.replace(minute=0, second=0, microsecond=0)
        hours = range((until - first) // timedelta(hours=1) + 1)
        moments = [_moment(first + timedelta(hours=h)) for h in hours]
        times = [{"day": moment, "hour": moment} for moment in moments]
    names = [name for name in request.each if name in used]
    done = set()
    for values in product(*(request.each[name] for name in names)):
        chosen = dict(zip(names, values))
        escaped = {name: quote(value, safe="") for name, value in chosen.items()}
        for moment in times:
            text = template.format(
                **escaped, **moment, since=_moment(since), until=_moment(until)
            )
            if text not in done:
                done.add(text)
                yield text, chosen


def dated(request: Request) -> bool:
    """Whether the request can ask for a past window."""
    templates = (request.prefix,) if request.bucket else request.urls
    fields = {name for t in templates for _, name, _, _ in Formatter().parse(t)}
    return bool(fields & {"since", "until", "day", "hour"})


def _moment(value):
    value = value.astimezone(UTC)
    return _Moment(*value.timetuple()[:6], value.microsecond, tzinfo=UTC)


@dataclass(frozen=True)
class Granule:
    """What an object's name says. A re-issued file differs only in `created`."""

    stem: str
    start: datetime
    end: datetime
    created: datetime


# How names spell their times, and how a name that starts at some moment begins.
_NAMES = {
    # OR_GLM-L2-LCFA_G19_s20263501200000_e20263501200200_c20263501200219.nc
    "goes_r": (
        re.compile(r"(.*_)s(\d{14})_e(\d{14})_c(\d{14})"),
        ("%Y%j%H%M%S%f",) * 3,
        "s%Y%j%H%M%S",
    ),
    # SATMS_j01_d20261216_t0000083_e0000399_b47027_c20261216002056529000_oebc_ops.h5
    "jpss_sdr": (
        re.compile(r"(.*_)d(\d{8}_t\d{7})_e(\d{7})_b\d+_c(\d{20})"),
        ("%Y%m%d_t%H%M%S%f", "%H%M%S%f", "%Y%m%d%H%M%S%f"),
        "d%Y%m%d_t%H%M%S",
    ),
    # EFIRE-VIIRSI_v1r3_n20_s202612160000365_e202612160002010_c202612160029125.nc
    "jpss_l2": (
        re.compile(r"(.*_)s(\d{15})_e(\d{15})_c(\d{15})"),
        ("%Y%m%d%H%M%S%f",) * 3,
        "s%Y%m%d%H%M%S",
    ),
}


def granule(names: str, key: str) -> Granule | None:
    """Read the times in an object's name, or None for any other kind of file."""
    pattern, formats, _ = _NAMES[names]
    if not (match := pattern.match(key)):
        return None
    stem, *texts = match.groups()
    start, end, created = (
        datetime.strptime(text, format).replace(tzinfo=UTC)
        for text, format in zip(texts, formats)
    )
    if names == "jpss_sdr":
        # The end has no date of its own and may fall after midnight.
        end = datetime.combine(start, end.timetz())
        if end < start:
            end += timedelta(days=1)
    return Granule(stem, start, end, created)


def first_key(names: str, stem: str, start: datetime) -> str:
    """Sorts before every object of this kind that starts at `start` or later."""
    return stem + start.strftime(_NAMES[names][2])


# Bodies to columns


def rows(source: Source, request: Request, payload: bytes) -> dict:
    """Decode a csv, json, geojson or text body into the request's dataset.

    Returns columns under their stored names, as `contract.build` wants them, with
    the rows that fail `where` left out. `from` names a csv or text heading, or a
    dotted path inside one JSON row, where a number picks from a list:
    `properties.mag`, `geometry.coordinates.0`.
    """
    decl = source.datasets[request.dataset]
    return select(decl, read(request, payload, decl), request.set)[0]


def read(request: Request, payload: bytes, decl: Dataset) -> dict[str, list]:
    """The fields of the feed that `decl` uses, under the feed's own names.

    A table without rows still has its heading, and JSON its empty list. Anything
    else is an error page or a truncated file, even when the server calls it OK.
    """
    text = payload.decode("utf-8-sig")
    if not text.strip():
        raise ValueError("the body is empty")
    if request.format in ("csv", "text"):
        lines = csv.reader(io.StringIO(text, newline=""))
        table = _table(lines if request.format == "csv" else _text_lines(text))
        _need(decl, table.keys() | request.set.keys() | request.each.keys())
        return table
    path = request.items or ("features" if request.format == "geojson" else None)
    found = json.loads(text)
    if path:
        try:
            found = _dig(found, path)
        except LookupError:
            raise ValueError(f"items = {path!r} is not in the feed") from None
    if not isinstance(found, list):
        raise TypeError(
            f"the feed holds {type(found).__name__} where rows were expected. "
            "Set items to the dotted path of the array"
        )
    result = {}
    for name in _wanted(decl):
        values, known = [], False
        for row in found:
            try:
                values.append(_dig(row, name))
                known = True
            except LookupError:
                values.append(None)
        if known:
            result[name] = values
    return result


def select(decl: Dataset, table: dict, fixed: dict[str, str]) -> tuple[dict, int]:
    """Apply `from` and `where`. Returns stored columns and how many rows it left out.

    `fixed` holds the request's `set` and `each` values. They serve as fields the
    rows do not have themselves.
    """
    n = max((len(values) for values in table.values()), default=0)
    stored = {name: c.from_ for name, c in decl.columns.items() if c.from_}
    if decl.shape == "grid":
        del stored["value"]
        stored |= {"total": ("total",), "count": ("count",)}
    if not n:
        return {name: np.array([], dtype=object) for name in stored}, 0
    table = {name: np.full(n, value, object) for name, value in fixed.items()} | {
        name: _array(values) for name, values in table.items()
    }
    if sizes := {name: len(v) for name, v in table.items() if len(v) != n}:
        raise ValueError(f"{decl.id}: columns differ in length, {n} rows but {sizes}")
    if decl.shape == "rows":
        _need(decl, table)
    keep = np.ones(n, dtype=bool)
    for name, op, operand in decl.where:
        keep &= _passes(table[name], op, operand)
    columns = {
        name: (table[from_[0]] if len(from_) == 1 else _joined(table, from_))[keep]
        for name, from_ in stored.items()
    }
    return columns, int(n - keep.sum())


def _wanted(decl):
    named = [name for column in decl.columns.values() for name in column.from_]
    return dict.fromkeys([*named, *(name for name, _, _ in decl.where)])


def _need(decl, fields):
    for name in _wanted(decl):
        if name not in fields:
            raise ValueError(
                f"{decl.id}: the feed has no field {name!r}, {suggest(name, fields)}"
            )


def _table(lines):
    """Columns of a table whose first line names them."""
    heading = [name.strip() for name in next(lines)]
    body = [line for line in lines if line]
    for i, line in enumerate(body):
        if len(line) != len(heading):
            raise ValueError(
                f"row {i + 1} has {len(line)} fields, the heading has {len(heading)}"
            )
    columns = zip(*body) if body else ((),) * len(heading)
    return {name: list(values) for name, values in zip(heading, columns)}


def _text_lines(text):
    """Split on "|" where the heading has one, otherwise on spaces."""
    lines = iter(text.splitlines())
    heading = next(lines).lstrip("# ")
    mark = "|" if "|" in heading else None
    yield heading.split(mark)
    for line in lines:
        if line.strip() and not line.startswith("#"):
            yield [value.strip() for value in line.split(mark)]


def _dig(value, path):
    for part in path.split("."):
        if value is None:
            return None
        if isinstance(value, list):
            value = value[int(part)] if part.isdecimal() else {}[part]
        elif isinstance(value, dict):
            value = value[part]
        else:
            raise KeyError(part)
    return value


def _array(values):
    if isinstance(values, np.ndarray):
        return values
    return pd.Series(values, dtype=object).to_numpy()


def _joined(table, names):
    parts = zip(*(table[name] for name in names))
    return _array(["".join("" if p is None else str(p) for p in row) for row in parts])


def _passes(values, op, operand):
    if op == "in":
        return np.any([_passes(values, "==", one) for one in operand], axis=0)
    if type(operand) in (int, float):
        # A csv holds its numbers as text. What is not a number compares false.
        values = pd.to_numeric(pd.Series(values), errors="coerce").to_numpy(float)
    elif isinstance(operand, str):
        values = np.array(["" if v is None else str(v) for v in values], dtype="T")
    return np.asarray(_OPS[op](values, operand), dtype=bool)


_OPS = {
    "==": np.equal,
    "!=": np.not_equal,
    ">=": np.greater_equal,
    "<=": np.less_equal,
    ">": np.greater,
    "<": np.less,
}
