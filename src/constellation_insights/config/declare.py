"""Read every declaration in the repository and list all their problems at once.

    constellations/<group>/constellation.toml   who observes
    sources/<id>/source.toml                    what is collected
    algorithms/<id>/algorithm.toml              what is computed
    phenomenologies/<id>.toml                   its products, for the application
    phenomenologies/<id>/phenomenology.toml     what a page shows
    notebooks/<id>.py                           the [tool.orbital] header

Each file is checked on its own, plus the platform names it uses. Whether a read
exists, an icon is bundled or a panel accepts its arguments is for `validate`.
"""

import re
import tomllib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import timedelta
from difflib import get_close_matches
from pathlib import Path
from string import Formatter
from urllib.parse import urlsplit

from ..notebook_state.time_range import duration
from .instruments import https_url, instrument_slug, legacy_slug
from .schema import DATUMS, EPOCH_FORMATS, FIXED, FRAMES, GRID_AXES

DESIGNS = (
    "complete",
    "windows",
    "capped",
    "block_max",
    "detections_only",
    "partial",
)
HEALTH = ("on-board", "self-measured", "modelled", "metadata", "operator")
OPS = ("==", "!=", ">=", "<=", ">", "<", "in")
STATS = (
    *("count", "distinct", "min", "max", "median", "mean", "sum", "rate"),
    *("share", "latest", "quantile", "gr_b", "max_sum", "age"),
)
PANELS = (
    *("series", "scatter", "hist", "exceedance", "profile"),
    *("grid", "events", "table", "custom"),
)
DERIVED_FIELDS = ("day_night", "solar_hour", "bin", "anomaly", "distance_to")

Where = tuple[tuple, ...]


@dataclass(frozen=True)
class Instrument:
    code: str
    name: str
    description: str = ""
    aliases: tuple[str, ...] = ()
    slug: str = ""
    url: str = ""


# The source of a study, or of one product, that its own data.py reads.
OWN_DATA = "data.py"


@dataclass(frozen=True)
class Platform:
    """A satellite under its NORAD number, or a craft or network under a slug."""

    id: str
    name: str
    group: str  # the constellation's folder
    group_name: str
    location: str  # orbit | l1 | ground
    agency: str
    order: int = 1000
    color: str | None = None
    aliases: tuple[str, ...] = ()
    summary: str = ""
    url: str = ""
    instruments: tuple[Instrument, ...] = ()
    feed: str | None = None  # CelesTrak query, satellites only
    model: dict = field(default_factory=dict)
    soh_notebook: str | None = None


@dataclass(frozen=True)
class Column:
    """One stored column. An empty `from_` means nothing has to be decoded."""

    from_: tuple[str, ...] = ()
    format: str | None = None  # strptime, s, ms or us. ISO 8601 text needs none
    map: dict = field(default_factory=dict)
    const: object = None
    by_platform: dict = field(default_factory=dict)
    scale: float = 1
    offset: float = 0
    type: str | None = None
    units: str | None = None
    name: str | None = None
    missing: bool = False
    datum: str | None = None


@dataclass(frozen=True)
class Grid:
    bounds: tuple[float, float, float, float]  # west, south, east, north
    shape: tuple[int, int]  # rows, columns


@dataclass(frozen=True)
class Dataset:
    id: str  # <source>/<dataset> or derived/<product>
    title: str
    frame: str
    key: tuple[str, ...]
    primary: str
    columns: dict[str, Column]
    shape: str = "rows"
    grid: Grid | None = None
    version: str | None = None
    partition: str = "day"
    keep: timedelta | None = None  # None keeps everything
    keep_from: str = "time"  # An open operating period has no end to expire.
    cadence: timedelta | None = None
    sampling: dict = field(default_factory=dict)
    origin: str | None = None
    health: str | None = None
    where: Where = ()  # on the feed's own column names
    # What to do with stored rows that a feed listing its whole period leaves out.
    unlisted: str = "keep"
    license: str = ""
    attribution: str = ""
    url: str = ""
    discards: str = ""
    # Every enabled name and alias, pointing at the name that is stored.
    platforms: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Request:
    format: str
    dataset: str | None = None
    urls: tuple[str, ...] = ()
    each: dict[str, tuple[str, ...]] = field(default_factory=dict)
    items: str | None = None
    bucket: str | None = None
    prefix: str | None = None
    names: str | None = None
    set: dict[str, str] = field(default_factory=dict)
    minutes: tuple[str, str] | None = None
    limit: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Source:
    id: str
    title: str
    agency: str
    license: str
    url: str
    hosts: tuple[str, ...]
    every: timedelta
    timeout: timedelta
    max_mb_per_run: float
    max_mb_per_day: float
    requests: tuple[Request, ...]
    datasets: dict[str, Dataset]  # by the short id used inside the file
    discards: str = ""
    adapter: Path | None = None
    context: tuple[str, ...] = ()
    parameters: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Product:
    id: str
    name: str
    version: str
    description: str
    kind: str
    inputs: dict[str, tuple[str, ...]]  # the first id with rows wins
    file: Path
    every: timedelta | None = None
    rule: dict = field(default_factory=dict)
    match: dict = field(default_factory=dict)
    entrypoint: str | None = None
    columns: dict[str, Column] = field(default_factory=dict)
    parameters: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Phenomenon:
    """A page. Tables stay as written because their keys are Python arguments."""

    id: str
    title: str
    icon: str
    accent: str
    order: int
    summary: str
    window: str
    reads: dict[str, tuple[str, ...]]  # the first alias is the main dataset
    file: Path
    eyebrow: str = ""
    windows: tuple[str, ...] = ()
    caveats: tuple[str, ...] = ()
    context: dict[str, tuple[str, ...]] = field(default_factory=dict)
    fields: dict[str, dict] = field(default_factory=dict)
    metrics: tuple[dict, ...] = ()
    filters: tuple[dict, ...] = ()
    list: dict = field(default_factory=dict)
    map: dict = field(default_factory=dict)
    record: dict = field(default_factory=dict)
    panels: tuple[dict, ...] = ()

    @property
    def notebook(self) -> Path:
        """The editable notebook of this page, which need not exist."""
        folder = self.file.parent
        if folder.parent.name != "phenomenologies":
            return folder / "notebook.py"  # the older phenomena/ pages
        root = folder.parents[1]
        return root / "notebooks/phenomenologies" / self.id / "notebook.py"


@dataclass(frozen=True)
class GeoProduct:
    """A named output of one phenomenology, such as flashes or storm cells."""

    id: str  # <phenomenology>.<product>
    phenomenology: str
    title: str
    source: str  # a published group, derived/<algorithm>@<version> or data.py
    geometry: str  # points | outlines | none
    symbol: str
    color: str
    icon: str
    mode: str
    complete: bool = False  # an empty window means zero, not unavailable


@dataclass(frozen=True)
class NotebookDecl:
    id: str
    title: str
    summary: str
    reads: tuple[str, ...]
    file: Path
    context: tuple[str, ...] = ()


@dataclass(frozen=True)
class Declarations:
    """Files with problems are left out. Disabled platforms are not listed."""

    platforms: dict[str, Platform] = field(default_factory=dict)
    sources: dict[str, Source] = field(default_factory=dict)
    products: dict[str, Product] = field(default_factory=dict)
    phenomena: dict[str, Phenomenon] = field(default_factory=dict)
    notebooks: dict[str, NotebookDecl] = field(default_factory=dict)
    # Each name and id that `enabled = false` switches off, with the file that does.
    disabled: dict[str, str] = field(default_factory=dict)

    @property
    def datasets(self) -> dict[str, Dataset]:
        """Collected datasets by full id."""
        return {d.id: d for s in self.sources.values() for d in s.datasets.values()}

    @property
    def platform_names(self) -> dict[str, str]:
        """What `Dataset.platforms` holds, for datasets built outside a source."""
        return {name: p.name for p in self.platforms.values() for name in _names(p)}


class DeclarationError(ValueError):
    def __init__(self, file: str, key: str, problem: str):
        super().__init__(": ".join(part for part in (file, key, problem) if part))
        self.file = file
        self.key = key
        self.problem = problem


def load(root: Path) -> tuple[Declarations, list[DeclarationError]]:
    """Load every declaration under `root`. A missing folder holds none."""
    errors = []
    platforms, names, disabled = _platforms(root, errors)
    sources = {}
    for doc in _documents(root, "sources/*/source.toml", errors):
        _fill_satellites(doc.table, platforms)
        source = _source(doc, names)
        # An unknown platform sets rows aside later. It does not stop the source.
        if not doc.errors:
            sources[source.id] = source
        _check_platforms(doc, names, disabled)
        errors += doc.errors
    products = {}
    for doc in _documents(root, "algorithms/*/algorithm.toml", errors):
        # Manifests that name pages belong to products.py until the cutover.
        if "pages" in doc.table:
            continue
        product = _product(doc)
        if not doc.errors:
            products[product.id] = product
        errors += doc.errors
    phenomena, page_errors = load_pages(root)
    errors.extend(page_errors)
    for doc in _documents(root, "phenomena/*/phenomenon.toml", errors):
        phenomenon = _phenomenon(doc)
        if phenomenon.id in phenomena:
            doc.fail("", f"Page {phenomenon.id!r} already has a phenomenology.toml")
        if not doc.errors:
            phenomena[phenomenon.id] = phenomenon
        errors += doc.errors
    notebooks = {}
    for path in sorted(root.glob("notebooks/*.py")):
        doc = _header(path, root, errors)
        if doc is None:
            continue
        notebook = _notebook(doc)
        if not doc.errors:
            notebooks[notebook.id] = notebook
        errors += doc.errors
    decls = Declarations(platforms, sources, products, phenomena, notebooks, disabled)
    return decls, errors


def suggest(name: str, known: Iterable[str]) -> str:
    """Point a misspelled name at its nearest match, or list the choices."""
    known = sorted(map(str, known))
    if close := get_close_matches(str(name), known, n=1):
        return f"did you mean {close[0]!r}?"
    return f"expected one of {known}" if known else "none are declared"


# Reading one file. Getters record a problem and carry on, so callers see None for
# a bad value and the file is left out once every key has been looked at.

_REQUIRED = object()


class _Document:
    def __init__(self, path: Path, root: Path, table: dict):
        self.path = path
        self.name = path.relative_to(root).as_posix()
        self.table = table
        self.errors = []

    def fail(self, key: str, problem: str):
        self.errors.append(DeclarationError(self.name, key, problem))

    def get(self, table: dict, at: str, key: str, parse: Callable, default=_REQUIRED):
        if key not in table:
            if default is not _REQUIRED:
                return default
            return self.fail(f"{at}{key}", "is required")
        try:
            return parse(table[key])
        except (TypeError, ValueError) as exc:
            return self.fail(f"{at}{key}", str(exc))

    def keys(self, table: dict, at: str, allowed: Iterable[str]):
        for key in table.keys() - set(allowed):
            self.fail(f"{at}{key}", f"unknown key, {suggest(key, allowed)}")

    def id(self, pattern=r"[a-z][a-z0-9_]*") -> str:
        name = self.path.stem if self.path.suffix == ".py" else self.path.parent.name
        if not re.fullmatch(pattern, name):
            self.fail("", f"{name!r} must be lowercase letters, digits and _")
        return name


def _documents(root, pattern, errors):
    for path in sorted(root.glob(pattern)):
        try:
            table = tomllib.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            name = path.relative_to(root).as_posix()
            errors.append(DeclarationError(name, "", f"is not valid TOML: {exc}"))
            continue
        yield _Document(path, root, table)


def _text(value):
    if not isinstance(value, str) or not value or value.strip() != value:
        raise ValueError("expected text without surrounding spaces")
    return value


def _flag(value):
    if not isinstance(value, bool):
        raise TypeError("must be true or false")
    return value


def _integer(value):
    if type(value) is not int:
        raise ValueError("must be an integer")
    return value


def _number(value):
    if type(value) not in (int, float):
        raise ValueError("must be a number")
    return value


def _positive(value):
    if _number(value) <= 0:
        raise ValueError("must be above 0")
    return value


def _table(value):
    if not isinstance(value, dict):
        raise TypeError("must be a table")
    return value


def _tables(value):
    if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
        raise ValueError("must be an array of tables")
    return tuple(value)


def _list(parse):
    def read(value):
        if not isinstance(value, list):
            raise TypeError("must be an array")
        items = tuple(parse(item) for item in value)
        if repeated := {str(i) for i in items if items.count(i) > 1}:
            raise ValueError(f"repeats {sorted(repeated)}")
        return items

    return read


def _filled(parse):
    def read(value):
        if not (result := parse(value)):
            raise ValueError("must not be empty")
        return result

    return read


def _one_of(*choices):
    def read(value):
        if value not in choices:
            raise ValueError(f"{value!r} is not valid, {suggest(value, choices)}")
        return value

    return read


def _window(value):
    duration(value)
    return value


def _keep(value):
    return None if value == "forever" else duration(value)


def _color(value):
    if not re.fullmatch(r"#[\da-fA-F]{6}", _text(value)):
        raise ValueError("must be #RRGGBB")
    return value


def _https(value):
    parts = urlsplit(_text(value))
    if (
        parts.scheme != "https"
        or not parts.hostname
        or "@" in parts.netloc
        or re.search(r"[\s\\]", value)
    ):
        raise ValueError(f"{value!r} must be an HTTPS address without credentials")
    return value


def _host(value):
    if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", _text(value)):
        raise ValueError(f"{value!r} must be a lowercase host name without a path")
    return value


def _dataset_id(value):
    if not re.fullmatch(r"[a-z][a-z0-9_]*/[a-z][a-z0-9_]*", _text(value)):
        raise ValueError(f"{value!r} must look like <source>/<dataset>")
    return value


def _fallback(value):
    """One dataset id, or several to try in order."""
    if isinstance(value, list):
        return _filled(_list(_dataset_id))(value)
    return (_dataset_id(value),)


def _reads(value):
    return {_text(alias): _fallback(ids) for alias, ids in _table(value).items()}


def _version(value):
    if not re.fullmatch(r"(0|[1-9]\d*)(\.(0|[1-9]\d*)){2}", _text(value), re.ASCII):
        raise ValueError("must be major.minor.patch")
    return value


def _where(value):
    """One ["column", op, value], or a list of them that must all hold."""
    if not isinstance(value, list):
        raise TypeError('must be ["column", "op", value]')
    triples = [value] if value and isinstance(value[0], str) else value
    for triple in triples:
        if not isinstance(triple, list) or len(triple) != 3:
            raise ValueError(f'{triple!r} must be ["column", "op", value]')
        column, op, operand = triple
        _text(column)
        _one_of(*OPS)(op)
        if (op == "in") != isinstance(operand, list):
            raise ValueError(f'{triple!r}: "in" takes a list, the others one value')
    return tuple(tuple(triple) for triple in triples)


# Platforms


_DIMENSIONS = {
    "width": (1, 6),
    "height": (1, 6),
    "depth": (1, 6),
    "panel_height": (0.5, 5),
    "primary_radius": (0.1, 2),
    "secondary_radius": (0.1, 2),
    "dish_radius": (0.1, 2),
}
# phenomena and related_notebooks are read by the old pages. Links are computed.
_IGNORED = ("phenomena", "related_notebooks")
_GROUP = (
    *("name", "order", "enabled", "agency", "color", "feed", "model"),
    *("instruments", "satellites", "platforms", *_IGNORED),
)
_MEMBER = (
    "name",
    "aliases",
    "agency",
    "summary",
    "url",
    "instruments",
    "soh_notebook",
    *_IGNORED,
)


def _platforms(root, errors):
    """Return the enabled platforms, their names and the file of each disabled name."""
    groups, taken, disabled = [], {}, {}
    for doc in _documents(root, "constellations/*/constellation.toml", errors):
        # Sites placed on the globe from a published feed. registry.py checks them.
        if "ground" in doc.table:
            continue
        enabled, order, members = _constellation(doc)
        for platform in members:
            _check_names(doc, platform, taken)
        if enabled:
            groups.append((order, doc.name, members, not doc.errors))
        else:
            disabled |= {name: doc.name for p in members for name in _names(p)}
        errors += doc.errors
    groups.sort(key=lambda group: group[:2])
    # A broken file still lends its names, so the sources using them load.
    names = {name: p.name for *_, ps, _ in groups for p in ps for name in _names(p)}
    platforms = {p.id: p for *_, ps, usable in groups if usable for p in ps}
    return platforms, names, disabled


def _fill_satellites(table, platforms):
    """Write out "satellites", so a new satellite is declared in one file only.

    In a request's ``each`` it stands for every enabled NORAD number. In a column's
    ``map`` it stands for the name of each.
    """
    orbiting = {id: p.name for id, p in platforms.items() if p.location == "orbit"}

    def tables(value):
        rows = value if isinstance(value, list) else []
        return [row for row in rows if isinstance(row, dict)]

    for request in tables(table.get("request")):
        if isinstance(each := request.get("each"), dict):
            for key, value in each.items():
                if value == "satellites":
                    each[key] = list(orbiting)
    for dataset in tables(table.get("dataset")):
        columns = dataset.get("columns")
        for column in columns.values() if isinstance(columns, dict) else ():
            if isinstance(column, dict) and column.get("map") == "satellites":
                column["map"] = dict(orbiting)


def _names(platform):
    return (platform.id, platform.name, *platform.aliases)


def load_constellations(root: Path, selected: Iterable[str]):
    """Read the satellites of the packages an application names, in its order.

    A package may be switched off with `enabled = false`, which only stops its
    collection. Errors without a file are about the application's own list.
    """
    members, errors, taken = [], [], {}
    selected = list(selected)
    known = {p.parent.name for p in root.glob("constellations/*/constellation.toml")}
    for index, name in enumerate(selected):
        at = f"app.constellations[{index}]"
        if not isinstance(name, str) or name not in known:
            problem = f"unknown constellation {name!r}, {suggest(name, known)}"
            errors.append(DeclarationError("", at, problem))
            continue
        if name in selected[:index]:
            errors.append(DeclarationError("", at, f"{name} is already listed"))
            continue
        for doc in _documents(
            root, f"constellations/{name}/constellation.toml", errors
        ):
            if not doc.table.get("satellites"):
                problem = (
                    f"{name!r} declares no [satellites.<NORAD id>]. "
                    "Ground stations come from the published inventory"
                )
                errors.append(DeclarationError("", at, problem))
                continue
            satellites = [p for p in _constellation(doc)[2] if p.location == "orbit"]
            for satellite in satellites:
                _check_names(doc, satellite, taken)
                _check_soh_notebook(doc, satellite, root)
            members += satellites
            errors += doc.errors
    return tuple(members), errors


def _check_names(doc, platform, taken):
    """Report a name, alias or ID that another platform already uses."""
    table = "satellites" if platform.location == "orbit" else "platforms"
    for name in {name.casefold(): name for name in _names(platform)}.values():
        if other := taken.get(name.casefold()):
            at = f"{table}.{platform.id}"
            doc.fail(at, f"{name!r} is already used in {other}")
        taken[name.casefold()] = doc.name


def _check_soh_notebook(doc, satellite, root):
    if not satellite.soh_notebook:
        return
    at = f"satellites.{satellite.id}.soh_notebook"
    file = (root / satellite.soh_notebook).resolve()
    if not file.is_relative_to(root.resolve()):
        doc.fail(at, f"{satellite.soh_notebook} is outside the project")
    elif not file.is_file():
        doc.fail(at, f"{satellite.soh_notebook} does not exist")


def _constellation(doc):
    table, get = doc.table, doc.get
    doc.keys(table, "", _GROUP)
    group = doc.id(r"[a-z][a-z0-9-]*")
    enabled = get(table, "", "enabled", _flag, True)
    order = get(table, "", "order", _integer, 1000)
    shared = {
        "group": group,
        "group_name": get(table, "", "name", _text),
        "order": order,
        "color": get(table, "", "color", _color, None),
    }
    agency = get(table, "", "agency", _text)
    feed = get(table, "", "feed", _feed, None)
    model = _model(doc, table, "")
    sensors = _instruments(doc)
    satellites = get(table, "", "satellites", _table, {}) or {}
    others = get(table, "", "platforms", _table, {}) or {}
    if not satellites and not others:
        doc.fail(
            "satellites", "add a [satellites.<NORAD id>] or [platforms.<id>] table"
        )

    members = []
    for kind, entries in (("satellites", satellites), ("platforms", others)):
        orbits = kind == "satellites"
        for key, entry in entries.items():
            at = f"{kind}.{key}"
            if not isinstance(entry, dict):
                doc.fail(at, "must be a table")
                continue
            at += "."
            if orbits and not re.fullmatch("[1-9][0-9]{0,8}", key, re.ASCII):
                doc.fail(f"{kind}.{key}", "must be a NORAD catalog number")
            if not orbits and not re.fullmatch("[a-z][a-z0-9-]*", key):
                doc.fail(f"{kind}.{key}", "must be lowercase letters, digits and -")
            for name in () if orbits else ("feed", "model"):
                if name in entry:
                    doc.fail(f"{at}{name}", "is only for [satellites.<NORAD id>]")
            if orbits and "location" in entry:
                doc.fail(f"{at}location", "is only for [platforms.<id>]")
            known = {"feed", "model", "location"}
            doc.keys({k: v for k, v in entry.items() if k not in known}, at, _MEMBER)
            url = get(entry, at, "url", _https, "")
            summary = get(entry, at, "summary", _text, "")
            if ("url" in entry) != ("summary" in entry):
                doc.fail(at[:-1], "summary and url go together")
            own_feed = get(entry, at, "feed", _feed, None) or feed or f"CATNR={key}"
            if own_feed.startswith("CATNR=") and own_feed != f"CATNR={key}":
                doc.fail(f"{at}feed", f"{own_feed} is another satellite")
            codes = get(entry, at, "instruments", _list(_text), tuple(sensors)) or ()
            for code in set(codes) - sensors.keys():
                doc.fail(f"{at}instruments", f"{code!r}: {suggest(code, sensors)}")
            name = get(entry, at, "name", _text)
            if name is None:
                continue
            location = "orbit"
            if not orbits:
                location = get(entry, at, "location", _one_of("l1", "ground"))
            members.append(
                Platform(
                    id=key,
                    name=name,
                    location=location,
                    agency=get(entry, at, "agency", _text, agency),
                    aliases=get(entry, at, "aliases", _list(_text), ()) or (),
                    summary=summary,
                    url=url,
                    instruments=tuple(sensors[c] for c in codes if c in sensors),
                    feed=own_feed if orbits else None,
                    model=model | _model(doc, entry, at) if orbits else {},
                    soh_notebook=get(entry, at, "soh_notebook", _soh_notebook, None),
                    **shared,
                )
            )
    return enabled, order if order is not None else 1000, members


def _feed(value):
    if not re.fullmatch(r"GROUP=[\w-]+|CATNR=[1-9][0-9]{0,8}", _text(value), re.ASCII):
        raise ValueError(f"{value!r} must be GROUP=<name> or CATNR=<NORAD id>")
    return value


def _soh_notebook(value):
    if not re.fullmatch(r"notebooks/soh/[a-z][a-z0-9_]*/notebook\.py", _text(value)):
        raise ValueError("must be a path like notebooks/soh/goes_19/notebook.py")
    return value


def _instruments(doc):
    sensors, slugs = {}, set()
    tables = doc.get(doc.table, "", "instruments", _table, {}) or {}
    for code, table in tables.items():
        at = f"instruments.{code}."
        if not isinstance(table, dict):
            doc.fail(at[:-1], "must be a table")
            continue
        doc.keys(table, at, ("name", "slug", "description", "url", "aliases"))
        slug = doc.get(table, at, "slug", instrument_slug, legacy_slug(code))
        if slug is not None:
            if slug in slugs:
                doc.fail(f"{at}slug", f"duplicate instrument slug {slug!r}")
            slugs.add(slug)
        sensors[code] = Instrument(
            code=code,
            name=doc.get(table, at, "name", _text),
            slug=slug,
            description=doc.get(table, at, "description", _text, ""),
            url=doc.get(table, at, "url", https_url, ""),
            aliases=doc.get(table, at, "aliases", _list(_text), ()),
        )
    return sensors


def _model(doc, owner, at):
    model = doc.get(owner, at, "model", _table, {}) or {}
    at += "model."
    doc.keys(
        model,
        at,
        ("deck", "panels", "wings", "side_sensor", "dark_body", *_DIMENSIONS),
    )
    doc.get(model, at, "deck", _one_of("imager", "boom", "radar"), None)
    for key in ("side_sensor", "dark_body"):
        doc.get(model, at, key, _flag, None)
    for key, high in (("panels", 12), ("wings", 2)):
        value = doc.get(model, at, key, _integer, None)
        if value is not None and not 1 <= value <= high:
            doc.fail(f"{at}{key}", f"must be from 1 to {high}")
    for key, (low, high) in _DIMENSIONS.items():
        value = doc.get(model, at, key, _number, None)
        if value is not None and not low <= value <= high:
            doc.fail(f"{at}{key}", f"must be from {low} to {high}")
    return model


# Sources


_COLUMN = (
    *("from", "format", "map", "const", "by_platform", "scale", "offset"),
    *("type", "units", "name", "missing", "datum"),
)
_LIMITS = {"count": _integer, "per": _window}
# What a listing or a downloaded file leaves behind. Files may add or override.
LEDGER = {
    "time": Column(("time",)),
    "end": Column(("end",)),
    "created": Column(("created",), type="time", name="File created"),
    "received": Column(("received",), type="time", name="File published"),
    "platform": Column(("platform",)),
    "instrument": Column(("instrument",)),
    "product": Column(("product",), type="string"),
    "object": Column(("object",), type="string"),
    "bytes": Column(("bytes",), type="int64", units="byte", name="File size"),
    "latency_s": Column(("latency_s",), units="s", name="Delivery latency"),
}


def _source(doc, names):
    table, get = doc.table, doc.get
    doc.keys(
        {k: v for k, v in table.items() if k != "credentials"},
        "",
        (
            *("title", "agency", "access", "license", "url", "hosts", "every"),
            *("timeout", "max_mb_per_run", "max_mb_per_day", "discards", "adapter"),
            *("context", "parameters", "request", "dataset"),
        ),
    )
    if "credentials" in table:
        doc.fail("credentials", "is not allowed. Only anonymous sources are collected")
    if get(table, "", "access", _text) not in (None, "open"):
        doc.fail("access", 'must be "open". Only free, anonymous sources are collected')
    adapter = get(table, "", "adapter", _one_of("adapter.py"), None)
    if adapter:
        adapter = doc.path.with_name(adapter)
        if not adapter.is_file():
            doc.fail("adapter", "adapter.py is not beside source.toml")
    hosts = get(table, "", "hosts", _filled(_list(_host))) or ()
    requests = [
        _request(doc, entry, f"request[{i}].", hosts, adapter)
        for i, entry in enumerate(get(table, "", "request", _tables, ()) or ())
    ]
    entries = get(table, "", "dataset", _filled(_tables)) or ()
    ids = [entry.get("id") for entry in entries]
    ledgers = {r.dataset for r in requests if r.format == "listing"}
    for entry in entries:
        if isinstance(sampling := entry.get("sampling"), dict):
            ledgers.add(sampling.get("ledger"))
    for i, request in enumerate(requests):
        if request.dataset and request.dataset not in ids:
            problem = f"{request.dataset!r}: {suggest(request.dataset, _strings(ids))}"
            doc.fail(f"request[{i}].dataset", problem)

    owner = {
        "license": get(table, "", "license", _text),
        "attribution": get(table, "", "agency", _text),
        "url": get(table, "", "url", _https),
        "discards": get(table, "", "discards", _text, ""),
        "platforms": names,
    }
    source_id = doc.id()
    datasets = {}
    for i, entry in enumerate(entries):
        short = get(entry, f"dataset[{i}].", "id", _identifier)
        at = f"dataset.{short}." if short else f"dataset[{i}]."
        if short and ids.count(short) > 1:
            doc.fail(at[:-1], "is declared twice")
        base = LEDGER if short in ledgers else {}
        datasets[short] = _dataset(doc, entry, at, f"{source_id}/{short}", base, owner)
        ledger = (entry.get("sampling") or {}) if short else {}
        ledger = ledger.get("ledger") if isinstance(ledger, dict) else None
        if ledger and ledger not in ids:
            doc.fail(
                f"{at}sampling.ledger", f"{ledger!r}: {suggest(ledger, _strings(ids))}"
            )
        filled = adapter or short in {request.dataset for request in requests}
        if short and not filled and entry.get("origin") != "import":
            doc.fail(at[:-1], "no request or adapter fills this dataset")
        asked = [r for r in requests if r.dataset == short]
        if datasets[short].unlisted == "remove" and not (
            len(asked) == 1 and len(asked[0].urls) == 1 and not asked[0].each
        ):
            problem = '"remove" needs the whole feed at one address, without an adapter'
            doc.fail(f"{at}unlisted", problem)
    return Source(
        id=source_id,
        title=get(table, "", "title", _text),
        agency=owner["attribution"],
        license=owner["license"],
        url=owner["url"],
        discards=owner["discards"],
        hosts=hosts,
        every=get(table, "", "every", duration),
        timeout=get(table, "", "timeout", duration),
        max_mb_per_run=get(table, "", "max_mb_per_run", _positive),
        max_mb_per_day=get(table, "", "max_mb_per_day", _positive),
        requests=tuple(requests),
        datasets=datasets,
        adapter=adapter,
        context=get(table, "", "context", _list(_dataset_id), ()),
        parameters=get(table, "", "parameters", _table, {}),
    )


def _strings(values):
    return [value for value in values if isinstance(value, str)]


def _identifier(value):
    if not re.fullmatch("[a-z][a-z0-9_]*", _text(value)):
        raise ValueError(f"{value!r} must be lowercase letters, digits and _")
    return value


def _request(doc, table, at, hosts, adapter):
    get = doc.get
    doc.keys(table, at, Request.__dataclass_fields__)
    formats = ("csv", "json", "geojson", "text", "file", "listing")
    format = get(table, at, "format", _one_of(*formats))
    dataset = get(table, at, "dataset", _identifier, None)
    if format == "file" and not adapter:
        doc.fail(f"{at}format", "a file needs an adapter to decode it")
    elif "dataset" not in table and (format == "listing" or not adapter):
        doc.fail(f"{at}dataset", "is required unless an adapter decodes the request")

    each = get(table, at, "each", _table, {}) or {}
    each = {k: get(each, f"{at}each.", k, _filled(_list(_text))) or () for k in each}
    known = {*each, "since", "until", "day", "hour"}
    urls = get(table, at, "urls", _filled(_list(_https)), ()) or ()
    prefix = get(table, at, "prefix", _text, None)
    for key, templates in (("urls", urls), ("prefix", (prefix,) if prefix else ())):
        for template in templates:
            for problem in _placeholders(template, known):
                doc.fail(f"{at}{key}", problem)
    for url in urls:
        if (host := urlsplit(url).hostname) not in hosts:
            doc.fail(f"{at}urls", f"{host} is not listed in hosts")
    bucket = get(table, at, "bucket", _text, None)
    if format == "listing" and not bucket:
        doc.fail(f"{at}bucket", "is required for a listing")
    elif bucket and urls:
        doc.fail(f"{at}urls", "use urls or bucket, not both")
    elif not bucket and "urls" not in table:
        doc.fail(f"{at}urls", "is required")
    parsers = _one_of("goes_r", "jpss_sdr", "jpss_l2")
    if bucket:
        get(table, at, "prefix", _text)
    names = get(table, at, "names", parsers, _REQUIRED if bucket else None)

    fixed = get(table, at, "set", _table, {}) or {}
    for key in fixed:
        get(fixed, f"{at}set.", key, _text)
    minutes = get(table, at, "minutes", _list(_minute), None)
    if minutes is not None and len(minutes) != 2:
        doc.fail(f"{at}minutes", 'must be a start and an end such as ["45", "05"]')
    limit = get(table, at, "limit", _table, {}) or {}
    doc.keys(limit, f"{at}limit.", _LIMITS)
    for key, parse in _LIMITS.items() if limit else ():
        get(limit, f"{at}limit.", key, parse)
    return Request(
        format=format,
        dataset=dataset,
        urls=urls,
        each=each,
        items=get(table, at, "items", _text, None),
        bucket=bucket,
        prefix=prefix,
        names=names,
        set=fixed,
        minutes=minutes,
        limit=limit,
    )


def _minute(value):
    if not re.fullmatch("[0-5][0-9]", _text(value)):
        raise ValueError(f"{value!r} must be two digits from 00 to 59")
    return value


def _placeholders(template, known):
    try:
        fields = [name for _, name, _, _ in Formatter().parse(template)]
    except ValueError as exc:
        return [f"{template!r}: {exc}"]
    return [
        f"{{{name}}} is not defined, {suggest(name, known)}"
        for name in fields
        if name is not None and name not in known
    ]


def _dataset(doc, table, at, id, base, owner):
    get = doc.get
    doc.keys(
        table,
        at,
        (
            *("id", "title", "shape", "grid", "frame", "key", "version", "primary"),
            *(
                "partition",
                "keep",
                "keep_from",
                "cadence",
                "sampling",
                "origin",
                "health",
            ),
            *("where", "unlisted", "columns"),
        ),
    )
    shape = get(table, at, "shape", _one_of("rows", "grid"), "rows")
    frame = get(table, at, "frame", _one_of(*FRAMES))
    columns = base | _columns(doc, table, at, required=not base)
    grid = None
    if shape == "grid":
        grid = _grid(doc, table, at, frame)
        needed = ("time", "platform", "value")
    else:
        needed = ("time", "platform", *FRAMES.get(frame, ()))
        if "grid" in table:
            doc.fail(f"{at}grid", 'is only for shape = "grid"')
    for name in needed:
        if name not in columns:
            doc.fail(
                f"{at}columns.{name}", f"is required for a {frame} {shape} dataset"
            )
    positions = {n for names in (*FRAMES.values(), *GRID_AXES.values()) for n in names}
    for name in sorted(columns.keys() & (positions - set(needed)) if frame else ()):
        doc.fail(f"{at}columns.{name}", f"a {frame} {shape} dataset cannot hold {name}")

    default_key = ("platform", "time") if shape == "grid" else _REQUIRED
    key = get(table, at, "key", _filled(_list(_text)), default_key) or ()
    primary = get(table, at, "primary", _text)
    version = get(table, at, "version", _text, None)
    for name, used in (("key", key), ("primary", (primary,)), ("version", (version,))):
        for column in used:
            if column and column not in columns:
                doc.fail(f"{at}{name}", f"{column!r}: {suggest(column, columns)}")
    if shape == "grid" and primary not in (None, "value"):
        doc.fail(f"{at}primary", 'must be "value" for a grid')

    sampling = get(table, at, "sampling", _table) or {}
    if "sampling" in table:
        under = f"{at}sampling."
        doc.keys(sampling, under, ("design", "note", "ledger"))
        design = get(sampling, under, "design", _one_of(*DESIGNS))
        get(sampling, under, "note", _text, None)
        needs_ledger = _REQUIRED if design == "windows" else None
        get(sampling, under, "ledger", _identifier, needs_ledger)
    keep_from = get(table, at, "keep_from", _one_of("time", "end"), "time")
    if keep_from == "end" and "end" not in columns:
        doc.fail(f"{at}keep_from", "requires an end column")
    return Dataset(
        id=id,
        title=get(table, at, "title", _text),
        frame=frame,
        shape=shape,
        grid=grid,
        key=key,
        primary=primary,
        version=version,
        columns=columns,
        partition=get(table, at, "partition", _one_of("day", "month"), "day"),
        keep=get(table, at, "keep", _keep),
        keep_from=keep_from,
        cadence=get(table, at, "cadence", duration, None),
        sampling=sampling,
        origin=get(table, at, "origin", _one_of("import"), None),
        health=get(table, at, "health", _one_of(*HEALTH), None),
        where=get(table, at, "where", _where, ()),
        unlisted=get(table, at, "unlisted", _one_of("keep", "remove"), "keep"),
        **owner,
    )


def _grid(doc, table, at, frame):
    grid = doc.get(table, at, "grid", _table)
    if grid is None:
        return None
    if frame == "space":
        doc.fail(f"{at}shape", "a grid needs frame 'earth' or 'sun'")
    at += "grid."
    doc.keys(grid, at, ("bounds", "shape"))
    bounds = doc.get(grid, at, "bounds", _sequence(_number, 4))
    shape = doc.get(grid, at, "shape", _sequence(_integer, 2))
    if bounds and not (bounds[0] < bounds[2] and bounds[1] < bounds[3]):
        doc.fail(f"{at}bounds", "must be [west, south, east, north]")
    elif bounds and frame == "earth":
        west, south, east, north = bounds
        if west < -180 or south < -90 or east > 180 or north > 90:
            doc.fail(f"{at}bounds", "must lie inside [-180, -90, 180, 90]")
    if shape and min(shape) < 1:
        doc.fail(f"{at}shape", "must be [rows, columns]")
    return Grid(bounds, shape)


def _sequence(parse, length):
    def read(value):
        if not isinstance(value, list) or len(value) != length:
            raise ValueError(f"must hold {length} numbers")
        return tuple(parse(item) for item in value)

    return read


def _columns(doc, owner, at, required=True):
    tables = doc.get(owner, at, "columns", _table, _REQUIRED if required else {})
    columns = {}
    for name, table in (tables or {}).items():
        under = f"{at}columns.{name}"
        if not re.fullmatch("[a-z][a-z0-9_]*", name):
            doc.fail(under, "must be lowercase letters, digits and _")
        if isinstance(table, dict):
            columns[name] = _column(doc, name, table, f"{under}.")
        else:
            doc.fail(under, "must be a table")
    return columns


def _column(doc, name, table, at):
    get = doc.get
    doc.keys(table, at, _COLUMN)
    missing = get(table, at, "missing", _flag, False)
    const = get(table, at, "const", _constant, None)
    if len(given := [key for key in ("from", "const", "missing") if key in table]) > 1:
        doc.fail(at[:-1], f"use only one of {given}")
    from_ = get(table, at, "from", _from, ())
    if not from_ and not ({"const", "missing", "by_platform"} & table.keys()):
        from_ = (name,)
    types = ("float64", "int64", "bool", "string", "time")
    type_ = get(table, at, "type", _one_of(*types), None)
    units = get(table, at, "units", _text, None)
    numeric = type_ in ("float64", "int64") or type(const) in (int, float)
    if name in FIXED and "units" in table:
        fixed = FIXED[name]["units"]
        doc.fail(f"{at}units", f"{name} is always stored in {fixed}. Remove units")
    elif name not in FIXED and numeric and "units" not in table:
        doc.fail(f"{at}units", 'is required for a number. Use "1" if dimensionless')
    elif units and type_ in ("bool", "string", "time"):
        doc.fail(f"{at}units", f"a {type_} column has no units")
    scaled = {"scale", "offset"} & table.keys()
    if scaled and not (units or name in FIXED):
        doc.fail(f"{at}{min(scaled)}", "is only for numbers. Add units")
    if "datum" in table and name != "elevation":
        doc.fail(f"{at}datum", "is only for elevation")
    return Column(
        from_=from_,
        format=get(table, at, "format", _format, None),
        map=get(table, at, "map", _filled(_table), {}),
        const=const,
        by_platform=get(table, at, "by_platform", _filled(_table), {}),
        scale=get(table, at, "scale", _number, 1),
        offset=get(table, at, "offset", _number, 0),
        type=type_,
        units=units,
        name=get(table, at, "name", _text, None),
        missing=missing,
        datum=get(table, at, "datum", _one_of(*DATUMS), None),
    )


def _constant(value):
    if type(value) not in (str, int, float, bool):
        raise ValueError("must be text, a number or true or false")
    return value


def _from(value):
    if isinstance(value, list):
        return _filled(_list(_text))(value)
    return (_text(value),)


def _format(value):
    if _text(value) not in EPOCH_FORMATS and "%" not in value:
        raise ValueError(
            f"{value!r} must be a strptime format or one of {list(EPOCH_FORMATS)}"
        )
    return value


def _check_platforms(doc, names, disabled):
    """Compare every platform a source names with the constellation files."""

    def check(at, values):
        for value in _strings(values):
            # One line switches a satellite off and on again, so its name may stay.
            if value not in names and value not in disabled:
                doc.fail(at, f"unknown platform {value!r}, {suggest(value, names)}")

    requests = doc.table.get("request")
    for i, request in enumerate(requests if isinstance(requests, list) else ()):
        if isinstance(fixed := request.get("set"), dict):
            check(f"request[{i}].set.platform", [fixed.get("platform")])
    datasets = doc.table.get("dataset")
    for i, dataset in enumerate(datasets if isinstance(datasets, list) else ()):
        columns = dataset.get("columns")
        for name, column in columns.items() if isinstance(columns, dict) else ():
            if not isinstance(column, dict):
                continue
            at = f"dataset.{dataset.get('id', i)}.columns.{name}."
            if isinstance(keys := column.get("by_platform"), dict):
                check(f"{at}by_platform", keys)
            if name == "platform":
                check(f"{at}const", [column.get("const")])
                if isinstance(codes := column.get("map"), dict):
                    check(f"{at}map", codes.values())


# Products


def _product(doc):
    table, get = doc.table, doc.get
    doc.keys(
        table,
        "",
        (
            *("name", "version", "description", "kind", "every", "inputs", "rule"),
            *("match", "entrypoint", "columns", "parameters"),
        ),
    )
    kind = get(table, "", "kind", _one_of("series", "events", "fusion"))
    inputs = get(table, "", "inputs", _filled(_reads)) or {}
    entrypoint = get(table, "", "entrypoint", _entrypoint, None)
    script = doc.path.with_name("compute.py")
    if entrypoint == "compute.py:compute" and not script.is_file():
        doc.fail("entrypoint", "compute.py is not beside algorithm.toml")
    rule, match = {}, {}
    if kind == "fusion":
        match = _match(doc, get(table, "", "match", _table) or {})
        if inputs and inputs.keys() != {"left", "right"}:
            doc.fail("inputs", "a fusion takes exactly left and right")
    elif "match" in table:
        doc.fail("match", 'is only for kind = "fusion"')
    if "rule" in table:
        rule = _rule(doc, get(table, "", "rule", _table) or {})
        if kind in ("series", "fusion"):
            doc.fail("rule", 'is only for kind = "events"')
    if kind == "events" and ("rule" in table) == ("entrypoint" in table):
        doc.fail("rule", "events need either [rule] or an entrypoint")
    if kind == "series" and "entrypoint" not in table:
        doc.fail("entrypoint", "is required for a series")
    if kind == "fusion" and "entrypoint" in table:
        doc.fail("entrypoint", "a fusion is computed from [match]")
    return Product(
        id=doc.id(),
        name=get(table, "", "name", _text),
        version=get(table, "", "version", _version),
        description=get(table, "", "description", _text),
        kind=kind,
        inputs=inputs,
        file=doc.path,
        every=get(table, "", "every", duration, None),
        rule=rule,
        match=match,
        entrypoint=entrypoint,
        columns=_columns(doc, table, "", required=False),
        parameters=get(table, "", "parameters", _table, {}),
    )


def _entrypoint(value):
    choices = (
        "compute.py:compute",
        "constellation_data.publishing.aggregations:compute",
    )
    return _one_of(*choices)(_text(value))


def _rule(doc, rule):
    get, at = doc.get, "rule."
    keys = ("column", "op", "value", "by", "min_reports", "max_gap", "extreme")
    doc.keys(rule, at, keys)
    get(rule, at, "column", _text)
    get(rule, at, "op", _one_of(*(op for op in OPS if op != "in")))
    get(rule, at, "value", _constant)
    get(rule, at, "by", _text, None)
    get(rule, at, "min_reports", _positive, None)
    get(rule, at, "max_gap", _window, None)
    get(rule, at, "extreme", _identifier, None)
    return rule


def _match(doc, match):
    get, at = doc.get, "match."
    doc.keys(match, at, ("time", "km", "same_platform", "pick", "take", "ratio"))
    get(match, at, "time", _window)
    get(match, at, "km", _positive, None)
    get(match, at, "same_platform", _flag, None)
    get(match, at, "pick", _pick, None)
    get(match, at, "take", _list(_text), None)
    if ratio := get(match, at, "ratio", _table, None):
        doc.keys(ratio, f"{at}ratio.", ("name", "of"))
        get(ratio, f"{at}ratio.", "name", _identifier)
        get(ratio, f"{at}ratio.", "of", _ratio)
    return match


def _pick(value):
    if not re.fullmatch(r"nearest|max:[a-z][a-z0-9_]*", _text(value)):
        raise ValueError(f'{value!r} must be "nearest" or "max:<column>"')
    return value


def _ratio(value):
    sides = _list(_text)(value)
    if len(sides) != 2 or not all(re.match(r"(left|right)\.", s) for s in sides):
        raise ValueError('must be two columns such as ["left.flux", "right.flux"]')
    return sides


def load_products(root: Path):
    """Read every [products.<name>] table without opening a store or a notebook.

    A product with a problem is returned too, so that a layer naming it is not
    reported a second time as unknown.
    """
    products, errors = {}, []
    recipes = {
        doc.path.parent.name: doc.table
        for doc in _documents(root, "algorithms/*/algorithm.toml", errors)
    }
    for doc in _documents(root, "phenomenologies/*.toml", errors):
        entries = doc.get(doc.table, "", "products", _table, {}) or {}
        study = _study_fields(doc) if entries else {}
        for name, entry in entries.items():
            at = f"products.{name}"
            if not re.fullmatch("[a-z][a-z0-9_]*", name):
                doc.fail(at, "must be lowercase letters, digits and _")
            elif not isinstance(entry, dict):
                doc.fail(at, "must be a table")
            else:
                id = f"{doc.path.stem}.{name}"
                products[id] = _geo_product(doc, study, entry, id, f"{at}.", recipes)
        errors += doc.errors
    return products, errors


_symbol = _one_of("dot", "bolt", "diamond", "ring")


def _study_fields(doc):
    """What every product of a study shares, so a bad value is reported once."""
    get, table = doc.get, doc.table
    sources = (f"observations/{doc.path.stem}",)
    return {
        "symbol": get(table, "", "symbol", _symbol, "dot"),
        "color": get(table, "", "color", _color),
        "icon": get(table, "", "icon", _text),
        "mode": get(
            table, "", "mode", _one_of("events", "stations", "series"), "events"
        ),
        "sources": get(table, "", "sources", _list(_text), sources),
        "body": get(table, "", "body", _one_of("earth", "sun"), "earth"),
    }


def _geo_product(doc, study, entry, id, at, recipes):
    get = doc.get
    doc.keys(entry, at, ("title", "source", "geometry", "symbol", "complete"))
    source = get(entry, at, "source", _text)
    geometry = get(entry, at, "geometry", _one_of("points", "outlines", "none"))
    product = GeoProduct(
        id=id,
        phenomenology=doc.path.stem,
        title=get(entry, at, "title", _text),
        source=source,
        geometry=geometry,
        symbol=get(entry, at, "symbol", _symbol, study["symbol"]),
        color=study["color"],
        icon=study["icon"],
        mode=study["mode"],
        complete=get(entry, at, "complete", _flag, False),
    )
    if source is None or geometry is None:
        return product
    if source == OWN_DATA:
        # The study reads this product itself, with layer() in its data.py.
        file = f"notebooks/phenomenologies/{doc.path.stem}/data.py"
        if not (doc.path.parents[1] / file).is_file():
            doc.fail(f"{at}source", f"needs {file} with a layer() function")
        if geometry == "outlines":
            doc.fail(f"{at}geometry", "data.py supplies points")
    elif source.startswith("derived/"):
        _check_recipe(doc, at, source, geometry, recipes)
    elif study["sources"] is not None and source not in study["sources"]:
        doc.fail(f"{at}source", f"{source!r} is not in sources")
    elif geometry == "outlines":
        doc.fail(f"{at}geometry", "outlines need a derived storms result")
    if geometry != "none" and study["body"] == "sun":
        doc.fail(f"{at}geometry", "a product on the Sun has no Earth position")
    return product


def _check_recipe(doc, at, source, geometry, recipes):
    """A derived product names its algorithm, the version and a fitting geometry."""
    name, _, version = source.removeprefix("derived/").partition("@")
    recipe = recipes.get(name)
    if recipe is None:
        doc.fail(f"{at}source", f"unknown algorithm {name!r}, {suggest(name, recipes)}")
        return
    declared, kind = recipe.get("version"), recipe.get("kind")
    if version != declared:
        doc.fail(
            f"{at}source",
            f"{name} declares version {declared}. Use derived/{name}@{declared}",
        )
    if geometry != ("outlines" if kind == "storms" else "none"):
        doc.fail(f"{at}geometry", f"{geometry!r} does not fit a {kind} result")


# Pages


def load_pages(root: Path):
    """Discover operational pages without importing any notebook or builder."""
    pages, errors = {}, []
    for doc in _documents(root, "phenomenologies/*/phenomenology.toml", errors):
        page = _phenomenon(doc, operational=True)
        if not doc.errors:
            pages[page.id] = page
        errors.extend(doc.errors)
    return dict(
        sorted(pages.items(), key=lambda item: (item[1].order, item[0]))
    ), errors


def _page_reads(value):
    reads = {}
    for alias, address in _table(value).items():
        if not re.fullmatch(
            r"phenomenologies/[a-z][a-z0-9_]*/merged/[a-z][a-z0-9_]*", _text(address)
        ):
            raise ValueError(
                f"{alias} requires phenomenologies/<page>/merged/<dataset>"
            )
        reads[_identifier(alias)] = (address,)
    return reads


def _phenomenon(doc, *, operational=False):
    table, get = doc.table, doc.get
    doc.keys(
        table,
        "",
        (
            *("title", "icon", "accent", "order", "summary", "eyebrow", "window"),
            *("windows", "caveats", "reads", "context", "fields", "metric", "filter"),
            *("list", "map", "record", "panel"),
        ),
    )
    reads = (
        get(table, "", "reads", _filled(_page_reads if operational else _reads)) or {}
    )
    context = get(table, "", "context", _reads, {}) or {}
    aliases = {**reads, **context}
    for alias in reads.keys() & context.keys():
        doc.fail(f"context.{alias}", "is already a name in [reads]")

    fields = get(table, "", "fields", _table, {}) or {}
    for name in fields:
        if entry := get(fields, "fields.", name, _filled(_table)):
            get(entry, f"fields.{name}.", "fn", _one_of(*DERIVED_FIELDS))
            get(entry, f"fields.{name}.", "unit", str, None)
    metrics = get(table, "", "metric", _tables) or ()
    if operational:
        _unique(doc, "metric", metrics)
    elif metrics and len(metrics) != 4:
        doc.fail("metric", f"a page has four metrics, not {len(metrics)}")
    for i, metric in enumerate(metrics):
        at = f"metric[{i}]."
        if operational:
            get(metric, at, "id", _identifier)
            doc.keys(metric, at, ("id", "label", "stat", "field", "unit"))
        get(metric, at, "label", _text)
        get(metric, at, "stat", _one_of(*STATS))
        _rows(doc, metric, at, aliases)
    filters = get(table, "", "filter", _tables, ()) or ()
    for i, entry in enumerate(filters):
        _filter(doc, entry, f"filter[{i}].", aliases)
    _unique(doc, "filter", filters)
    panels = get(table, "", "panel", _tables) or ()
    for i, panel in enumerate(panels):
        _panel(doc, panel, f"panel[{i}].", aliases)
    _unique(doc, "panel", panels)
    window = get(table, "", "window", _window)
    windows = get(table, "", "windows", _list(_window), ()) or ()
    if windows and window and window not in windows:
        doc.fail("window", f"{window!r} is not one of windows {list(windows)}")
    return Phenomenon(
        id=doc.id(),
        title=get(table, "", "title", _text),
        icon=get(table, "", "icon", _text),
        accent=get(table, "", "accent", _color),
        order=get(table, "", "order", _integer),
        summary=get(table, "", "summary", _text),
        eyebrow=get(table, "", "eyebrow", _text, ""),
        window=window,
        windows=windows,
        caveats=get(table, "", "caveats", _list(_text)),
        reads=reads,
        context=context,
        fields=fields,
        metrics=metrics,
        filters=filters,
        list=_events(doc),
        map=_map(doc, aliases),
        record=_record(doc),
        panels=panels,
        file=doc.path,
    )


def _unique(doc, at, entries):
    ids = [entry.get("id") for entry in entries if entry.get("id")]
    for repeated in {str(i) for i in ids if ids.count(i) > 1}:
        doc.fail(at, f"id {repeated!r} is used twice")


def _rows(doc, table, at, aliases):
    """Which rows a metric, layer or panel starts from."""
    _alias(doc, table, at, "data", aliases)
    doc.get(table, at, "where", _where, None)


def _alias(doc, table, at, key, aliases, default=None):
    alias = doc.get(table, at, key, _text, default)
    if alias and alias not in aliases:
        doc.fail(f"{at}{key}", f"{alias!r}: {suggest(alias, aliases)}")


def _filter(doc, table, at, aliases):
    get = doc.get
    kind = get(table, at, "type", _one_of("choice", "place"), None)
    get(table, at, "id", _identifier)
    get(table, at, "label", _text)
    if kind == "place":
        keys = ("places", "key", "radius", "radii", "on", "default")
        _alias(doc, table, at, "places", aliases, _REQUIRED)
        get(table, at, "key", _text)
        radius = get(table, at, "radius", _positive)
        radii = get(table, at, "radii", _filled(_list(_positive)), None)
        if radius and radii and radius not in radii:
            doc.fail(f"{at}radius", f"{radius} is not one of radii {list(radii)}")
        for alias in get(table, at, "on", _filled(_list(_text))) or ():
            if alias not in aliases:
                doc.fail(f"{at}on", f"{alias!r}: {suggest(alias, aliases)}")
    else:
        keys = ("field", "op", "options", "default", "words")
        needed = _REQUIRED if kind is None else None
        get(table, at, "field", _text)
        get(table, at, "op", _one_of(*OPS), needed)
        options = get(table, at, "options", _filled(_list(_constant)), needed)
        default = get(table, at, "default", _constant, needed)
        get(table, at, "words", _text, needed)
        if options and default is not None and default not in options:
            doc.fail(f"{at}default", f"{default!r} is not one of {list(options)}")
    doc.keys(table, at, ("id", "label", "type", *keys))


def _events(doc):
    table = doc.get(doc.table, "", "list", _filled(_table), {}) or {}
    if table:
        doc.keys(table, "list.", ("title", "sort", "value", "text"))
        doc.get(table, "list.", "title", _text, None)
        for key in ("sort", "value", "text"):
            doc.get(table, "list.", key, _text)
    return table


def _map(doc, aliases):
    table = doc.get(doc.table, "", "map", _table, {}) or {}
    doc.keys(table, "map.", ("size", "color", "classes", "reduce", "layers", "view"))
    for key in ("size", "color", "reduce"):
        doc.get(table, "map.", key, _text, None)
    doc.get(table, "map.", "classes", _filled(_list(_number)), None)
    doc.get(table, "map.", "view", _one_of("map", "globe"), None)
    for i, layer in enumerate(doc.get(table, "map.", "layers", _tables, ()) or ()):
        _rows(doc, layer, f"map.layers[{i}].", aliases)
    return table


def _record(doc):
    table = doc.get(doc.table, "", "record", _filled(_table), {}) or {}
    if table:
        doc.keys(table, "record.", ("fields", "link"))
        doc.get(table, "record.", "fields", _filled(_list(_text)))
        doc.get(table, "record.", "link", _text, None)
    return table


def _panel(doc, table, at, aliases):
    """The shared keys. A kind's own arguments are bound to its function later."""
    get = doc.get
    get(table, at, "id", _identifier)
    get(table, at, "kind", _one_of(*PANELS))
    get(table, at, "title", _text)
    _rows(doc, table, at, aliases)
    get(table, at, "refs", _tables, None)
    get(table, at, "caveats", _list(_text), None)
    get(table, at, "width", _one_of(1, 2), None)
    get(table, at, "basis", _text, None)
    get(table, at, "ignore", _list(_text), None)


# Notebooks


def _header(path, root, errors):
    """The [tool.orbital] table of a PEP 723 header, or None without one."""
    block = re.search(
        r"^# /// script\n((?:#(?: .*)?\n)+?)# ///$",
        path.read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    if not block:
        return None
    text = "".join(line[2:] + "\n" for line in block[1].splitlines())
    try:
        table = tomllib.loads(text).get("tool", {}).get("orbital")
    except ValueError as exc:
        name = path.relative_to(root).as_posix()
        errors.append(DeclarationError(name, "", f"the script header: {exc}"))
        return None
    return None if table is None else _Document(path, root, table)


def _notebook(doc):
    at = "tool.orbital."
    doc.keys(doc.table, at, ("title", "summary", "reads", "context"))
    return NotebookDecl(
        id=doc.id(),
        title=doc.get(doc.table, at, "title", _text),
        summary=doc.get(doc.table, at, "summary", _text),
        reads=doc.get(doc.table, at, "reads", _filled(_list(_dataset_id))),
        context=doc.get(doc.table, at, "context", _list(_dataset_id), ()),
        file=doc.path,
    )
