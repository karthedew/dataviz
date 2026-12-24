"""Check everything that can be wrong across files, without a network or a lake.

`declare.load` checks each file on its own. This adds what needs a second file:
references, columns, icons, panel arguments, product cycles, what a sampling design
can support, where data may come from and what an adapter may import.
"""

import ast
import inspect
import json
import re
from collections.abc import Iterable, Iterator
from fnmatch import fnmatch
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from .._paths import ASSETS
from .declare import (
    DeclarationError,
    Declarations,
    Phenomenon,
    Product,
    Source,
    load,
    load_products,
    suggest,
)
from .platforms import feeds
from .schema import GRID_AXES

ICONS = ASSETS / "vendor/icons.json"
# Paid, login-gated or foreign satellite data. Matched against hosts and buckets.
DENIED = (
    *("*sentinel-*", "usgs-landsat", "meeo-*", "noaa-himawari*", "noaa-gk2a-pds"),
    *("noaa-gmgsi-pds", "gnss-ro-data", "*.earthdatacloud.nasa.gov"),
    *("*.earthdata.nasa.gov", "*.eosdis.nasa.gov", "*.eumetsat.int"),
    *("*.copernicus.eu", "*.eox.at"),
)
# Open, anonymous services on otherwise login-gated NASA domains.
OPEN = (
    *("cmr.earthdata.nasa.gov", "gibs.earthdata.nasa.gov"),
    "firms.modaps.eosdis.nasa.gov",
)
NETWORK = {
    *("socket", "urllib", "urllib3", "http", "requests", "httpx", "aiohttp"),
    *("boto3", "botocore", "s3fs", "fsspec", "subprocess"),
}
CDN = re.compile(
    r"(?:https?:)?//[\w.-]*"
    r"(?:cdn[\w-]*\.|unpkg\.com|jsdelivr\.net|googleapis\.com|gstatic\.com|esm\.sh)"
)

# What a sample cannot support. The page engine refuses the same list at run time.
REFUSED = {
    "capped": (("count", "rate", "sum"), "the feed stops at a fixed number of rows"),
    "block_max": (("sum", "fit"), "only the largest value of each block is kept"),
    "detections_only": (("rate",), "nobody recorded when nothing could be detected"),
    "windows": (("count", "rate"), "only part of the time was observed"),
}

_SHARED_METRIC = ("label", "stat", "data", "where", "unit", "format")
_SHARED_PANEL = (
    *("id", "kind", "title", "data", "where", "refs", "caveats", "width", "basis"),
    "ignore",
)
# The panel arguments that name a column.
_PANEL_COLUMNS = {
    "series": ("y", "by"),
    "scatter": ("x", "y", "color", "size"),
    "hist": ("x", "by"),
    "exceedance": ("x",),
    "profile": ("group", "y"),
    "grid": ("x", "y", "value"),
    "events": ("lane", "color"),
    "table": ("columns", "sort"),
}
_EVENT = ("time", "end", "hours", "platform", "lat", "lon", "elevation")
_FUSED = (
    *("matched", "candidates", "dt_s", "distance_km"),
    *("right_platform", "right_key", "right_observed"),
)


def run(root: Path, read=None) -> list[DeclarationError]:
    """List every problem under `root`. Nothing is imported from the files checked.

    `read` loads a page's observations, as in `ci.project`. Without it, metrics and
    panels are not tried on data.
    """
    decls, errors = load(root)
    catalog = _Catalog(root, decls, errors)
    problems = [*errors, *load_products(root)[1]]
    for source in decls.sources.values():
        problems += _source(source, catalog)
    problems += _orbits(decls)
    for path in sorted(root.glob("sources/*/adapter.py")):
        problems += _adapter(path, root)
    for product in decls.products.values():
        problems += _product(product, catalog)
    problems += _cycles(decls.products, root)
    for page in decls.phenomena.values():
        if page.file.name == "phenomenology.toml":
            from ..science.page import check_page

            try:
                check_page(page, root, read)
            except (ValueError, OSError, KeyError) as exc:
                problems.append(
                    DeclarationError(
                        page.file.relative_to(root).as_posix(), "", str(exc)
                    )
                )
        else:
            problems += _page(page, catalog)
    problems += _notebooks(catalog)
    problems += _outside(root)
    return problems


def refusals(source: Source, root: Path) -> list[DeclarationError]:
    """Why a source must not run at all: where it reads, or what its adapter imports."""
    file = _File(root / f"sources/{source.id}/source.toml", root)
    _hosts(source, file)
    if source.adapter:
        file.problems += _adapter(source.adapter, root)
    return file.problems


def refused(sampling: dict, statistic: str, observed: bool = False) -> str | None:
    """Say why a sample cannot support count, rate, sum or fit, or return None.

    `observed` means the dataset's ledger is at hand, so a rate can be divided by
    the time that was observed.
    """
    design = sampling.get("design")
    statistics, reason = REFUSED.get(design, ((), ""))
    if statistic not in statistics:
        return None
    if design == "windows" and statistic == "rate" and observed:
        return None
    return f"{statistic} is not valid for {design} data, {reason}"


class _Catalog:
    """What each dataset id leads to. A broken file is reported once, not by its users."""

    def __init__(self, root, decls: Declarations, errors):
        self.root = root
        self.decls = decls
        self.broken = {error.file for error in errors}
        products = {f"derived/{id}": p for id, p in decls.products.items()}
        self.entries = {**decls.datasets, **products}
        self.known = {}

    def missing(self, id) -> str | None:
        owner, name = id.split("/")
        file = f"sources/{owner}/source.toml"
        if owner == "derived":
            file = f"algorithms/{name}/algorithm.toml"
        if id in self.entries or (
            file in self.broken and owner not in self.decls.sources
        ):
            return None
        return f"no dataset {id!r}, {suggest(id, self.entries)}"

    def columns(self, id) -> set[str] | None:
        """The stored columns, or None when only running the product can tell."""
        if id not in self.known:
            self.known[id] = None  # what a product that reads itself gets to see
            self.known[id] = self._columns(id)
        return self.known[id]

    def _columns(self, id):
        entry = self.entries.get(id)
        if entry is None:
            return None
        if not isinstance(entry, Product):
            axes = GRID_AXES[entry.frame] if entry.shape == "grid" else ("_key",)
            return {*entry.columns, *axes}
        if entry.rule:
            made = {entry.rule.get("by"), entry.rule.get("extreme")} - {None}
            return {*_EVENT, *made, "_key"}
        if entry.match:
            left = [self.columns(id) for id in entry.inputs["left"]]
            if None in left:
                return None
            taken = {f"right_{name}" for name in entry.match.get("take", ())}
            ratio = {entry.match["ratio"]["name"]} if "ratio" in entry.match else set()
            return set.intersection(*left) | taken | ratio | {*_FUSED}
        return {*entry.columns, *_EVENT, "_key"} if entry.columns else None

    def sampling(self, id) -> dict:
        return getattr(self.entries.get(id), "sampling", {})


class _File:
    """Collects the problems of one file."""

    def __init__(self, path, root):
        self.name = path.relative_to(root).as_posix()
        self.problems = []

    def fail(self, key, problem):
        self.problems.append(DeclarationError(self.name, key, problem))

    def reads(self, at, reads, catalog):
        for alias, ids in reads.items():
            for id in ids:
                if problem := catalog.missing(id):
                    self.fail(f"{at}{alias}", problem)


# Sources


def _source(source: Source, catalog):
    file = _File(catalog.root / f"sources/{source.id}/source.toml", catalog.root)
    file.reads("", {"context": source.context}, catalog)

    _hosts(source, file)
    for request in source.requests:
        if request.bucket and not any(
            host.startswith(f"{request.bucket}.s3") for host in source.hosts
        ):
            file.fail("hosts", f"add {request.bucket}.s3.amazonaws.com for the bucket")
    return file.problems


def _hosts(source, file):
    """Only free U.S. sources that need no login."""

    def allowed(key, *names):
        if any(name not in OPEN and fnmatch(name, d) for name in names for d in DENIED):
            file.fail(key, f"{names[0]} is paid, needs a login or is not a U.S. source")

    for host in source.hosts:
        allowed("hosts", host, host.split(".")[0])
    for i, request in enumerate(source.requests):
        for url in request.urls:
            # s3.amazonaws.com/<bucket>/... names the bucket in the path.
            allowed(f"request[{i}].urls", *urlsplit(url).path.split("/")[1:2])
        if request.bucket:
            allowed(f"request[{i}].bucket", request.bucket)


def _orbits(decls):
    """Compare what is asked of CelesTrak with the satellites that are enabled."""
    asked = {}
    for source in decls.sources.values():
        for i, request in enumerate(source.requests):
            urls = request.urls
            for name, values in request.each.items():
                urls = [u.replace(f"{{{name}}}", v) for u in urls for v in values]
            for parts in map(urlsplit, urls):
                if parts.hostname == "celestrak.org":
                    at = (f"sources/{source.id}/source.toml", f"request[{i}].urls")
                    asked |= {
                        f"{key}={value}": at
                        for key, value in parse_qsl(parts.query)
                        if key in ("GROUP", "CATNR")
                    }
    if not asked:
        return
    satellites = decls.platforms
    for query, at in asked.items():
        kind, value = query.split("=")
        if kind == "CATNR" and value not in satellites.keys() | decls.disabled.keys():
            yield DeclarationError(*at, f"{query} is not a declared satellite")
    file, key = next(iter(asked.values()))
    for query, ids in feeds(satellites).items():
        for id in ids:
            if query not in asked and f"CATNR={id}" not in asked:
                name = satellites[id].name
                yield DeclarationError(file, key, f"add CATNR={id} for {name}")


def _adapter(path, root):
    """An adapter only decodes. Downloads stay in fetch.py, which has the rules."""
    file = _File(path, root)
    if tree := _parse(file, path):
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for name in names:
                if name.split(".")[0] in NETWORK:
                    file.fail(
                        f"line {node.lineno}",
                        f"an adapter cannot import {name}. List what to download in "
                        "source.toml or return it from follow()",
                    )
        if "decode" not in _functions(tree):
            file.fail("", "needs a function decode(path, meta)")
    return file.problems


def _parse(file, path):
    try:
        return ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError as exc:
        file.fail(f"line {exc.lineno}", f"is not valid Python: {exc.msg}")


def _functions(tree):
    return [node.name for node in tree.body if isinstance(node, ast.FunctionDef)]


# Products


def _product(product: Product, catalog):
    file = _File(product.file, catalog.root)
    file.reads("inputs.", product.inputs, catalog)

    def columns(alias, key, names):
        for id in product.inputs[alias]:
            known = catalog.columns(id)
            for name in names if known else ():
                if name not in known:
                    file.fail(key, f"{name!r} is not in {id}, {suggest(name, known)}")

    for alias in product.inputs if product.rule else ():
        for key in ("column", "by"):
            if key in product.rule:
                columns(alias, f"rule.{key}", [product.rule[key]])
    if match := product.match:
        columns("right", "match.take", match.get("take", ()))
        if (pick := match.get("pick", "nearest")) != "nearest":
            columns("right", "match.pick", [pick.removeprefix("max:")])
        for column in match.get("ratio", {}).get("of", ()):
            side, name = column.split(".", 1)
            columns(side, "match.ratio.of", [name])
        located = [
            {"lat", "lon"} <= (catalog.columns(id) or set())
            for side in ("left", "right")
            for id in product.inputs[side]
        ]
        if all(located) and "km" not in match:
            file.fail("match.km", "is required when both sides have lat and lon")
    if product.entrypoint == "compute.py:compute":
        script = product.file.with_name("compute.py")
        code = _File(script, catalog.root)
        tree = _parse(code, script)
        if tree and "compute" not in _functions(tree):
            code.fail("", "needs a function compute(inputs, parameters)")
        file.problems += code.problems
    return file.problems


def _cycles(products: dict[str, Product], root) -> Iterator[DeclarationError]:
    uses = {
        id: [
            other.removeprefix("derived/")
            for ids in product.inputs.values()
            for other in ids
            if other.startswith("derived/")
        ]
        for id, product in products.items()
    }
    while True:
        try:
            TopologicalSorter(uses).prepare()
            return
        except CycleError as exc:
            loop = exc.args[1][::-1]
            file = products[loop[0]].file.relative_to(root).as_posix()
            path = " -> ".join(loop)
            yield DeclarationError(file, "inputs", f"depends on itself: {path}")
            del uses[loop[0]]


# Pages


def _page(page: Phenomenon, catalog):
    file = _File(page.file, catalog.root)
    # These older declarations describe a page engine that is not distributed.
    # Keep reporting their other errors, without claiming the page can render.
    try:
        from .. import panels
    except ImportError:
        panels = None
        file.fail(
            "",
            "Legacy phenomenon.toml pages require a panel engine that is not installed. "
            "Use a registered Marimo notebook or the supported "
            "phenomenologies/<id>/phenomenology.toml preview format.",
        )
    file.reads("reads.", page.reads, catalog)
    file.reads("context.", page.context, catalog)
    icons = json.loads(ICONS.read_bytes())
    if page.icon not in icons:
        file.fail("icon", f"{page.icon!r} is not bundled, {suggest(page.icon, icons)}")
    aliases = {**page.reads, **page.context}
    main = next(iter(page.reads))
    added = {*page.fields}
    if any(entry.get("type") == "place" for entry in page.filters):
        added.add("distance_km")

    def columns(key, names: Iterable[str], alias=None):
        for id in aliases[alias or main]:
            known = catalog.columns(id)
            for name in names if known else ():
                if name not in known | added:
                    file.fail(key, f"{name!r} is not in {id}, {suggest(name, known)}")

    def rows(at, table):
        where = table.get("where", [])
        triples = [where] if where and isinstance(where[0], str) else where
        columns(f"{at}where", [t[0] for t in triples], table.get("data"))

    def supports(key, table, statistic):
        # A fallback is refused on the page itself, because it is seldom in use.
        id = aliases[table.get("data", main)][0]
        sampling = catalog.sampling(id)
        ledger = f"{id.split('/')[0]}/{sampling.get('ledger')}"
        observed = any(ledger in ids for ids in aliases.values())
        if reason := refused(sampling, statistic, observed):
            if sampling["design"] == "windows" and statistic == "rate":
                reason += f". Add {ledger} to [context]"
            file.fail(key, reason)

    for i, metric in enumerate(page.metrics):
        at = f"metric[{i}]."
        rows(at, metric)
        if "field" in metric:
            columns(f"{at}field", [metric["field"]], metric.get("data"))
        if panels is not None:
            _bind(file, at, panels.STATS[metric["stat"]], metric, _SHARED_METRIC)
        statistic = {"max_sum": "sum", "gr_b": "fit"}.get(
            metric["stat"], metric["stat"]
        )
        supports(f"{at}stat", metric, statistic)
    for i, entry in enumerate(page.filters):
        at = f"filter[{i}]."
        if entry.get("type") == "place":
            columns(f"{at}key", [entry["key"]], entry["places"])
        else:
            columns(f"{at}field", [entry["field"]])
    for key in page.list.keys() - {"title"}:
        columns(f"list.{key}", [page.list[key].removeprefix("-")])
    _layer(page.map, "map.", columns, supports)
    for i, layer in enumerate(page.map.get("layers", ())):
        rows(f"map.layers[{i}].", layer)
        _layer(layer, f"map.layers[{i}].", columns, supports)
    columns("record.fields", page.record.get("fields", ()))
    if "link" in page.record:
        columns("record.link", [page.record["link"]])
    for i, panel in enumerate(page.panels):
        at = f"panel[{i}]."
        kind = panel["kind"]
        rows(at, panel)
        if panels is not None:
            _bind(file, at, getattr(panels, kind), panel, _SHARED_PANEL)
        for key in _PANEL_COLUMNS.get(kind, ()):
            names = panel.get(key, [])
            names = names if isinstance(names, list) else [names]
            names = [n.removeprefix("-") for n in names]
            columns(f"{at}{key}", names, panel.get("data"))
        if kind == "custom" and "call" in panel:
            _call(file, f"{at}call", panel["call"], page, catalog.root)
        counts = kind == "grid" or (kind == "series" and "y" not in panel)
        if reduce := panel.get("reduce", "count" if counts else None):
            supports(f"{at}reduce", panel, reduce)
        if panel.get("fit"):
            supports(f"{at}fit", panel, "fit")
    return file.problems


def _layer(table, at, columns, supports):
    """The main map and each extra layer name columns the same way."""
    for key in ("size", "color"):
        if key in table:
            columns(f"{at}{key}", [table[key]], table.get("data"))
    if "reduce" in table:
        supports(f"{at}reduce", table, table["reduce"])


def _bind(file, at, function, table, shared):
    """TOML keys are Python arguments, so Python itself says which are wrong."""
    arguments = {k: v for k, v in table.items() if k not in shared}
    signature = inspect.signature(function)
    try:
        signature.bind(None, **arguments)
    except TypeError:
        accepted = dict(list(signature.parameters.items())[1:])
        name = function.__name__
        for key in arguments.keys() - accepted.keys():
            fix = suggest(key, accepted)
            file.fail(f"{at}{key}", f"is not an argument of {name}, {fix}")
        for key, parameter in accepted.items():
            if parameter.default is parameter.empty and key not in arguments:
                file.fail(f"{at}{key}", f"is required by {name}")


def _call(file, key, call, page, root):
    name = call.removeprefix("panels.py:")
    script = page.file.with_name("panels.py")
    if name == call or not script.is_file():
        file.fail(key, f"{call!r} must be panels.py:<function>, beside this file")
        return
    code = _File(script, root)
    tree = _parse(code, script)
    file.problems += code.problems
    if tree and name not in _functions(tree):
        file.fail(key, f"no function {name!r}, {suggest(name, _functions(tree))}")


def _notebooks(catalog):
    for notebook in catalog.decls.notebooks.values():
        file = _File(notebook.file, catalog.root)
        at = "tool.orbital."
        file.reads(at, {"reads": notebook.reads, "context": notebook.context}, catalog)
        page = catalog.decls.phenomena.get(notebook.id)
        if page and page.notebook.is_file():
            file.fail("", f"/n/{notebook.id}/ is already phenomena/{notebook.id}")
        declared = {*notebook.reads, *notebook.context}
        if tree := _parse(file, notebook.file):
            for id in sorted(_literal_reads(tree) - declared):
                file.fail(f"{at}reads", f"add {id!r}, which the notebook reads")
        yield from file.problems


def _literal_reads(tree):
    return {
        node.args[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "read"
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and re.fullmatch(r"[a-z]\w*/[a-z]\w*", str(node.args[0].value))
    }


def _outside(root):
    """Pages work offline, so nothing they load may come from another server."""
    patterns = (
        "src/constellation_insights/*.py",
        "src/constellation_insights/assets/*.js",
        "src/constellation_insights/assets/*.css",
        "phenomena/*/*.py",
        "phenomenologies/*/*.py",
        "notebooks/**/*.py",
        "notebooks/**/views/*/*.html",
    )
    for path in sorted(p for pattern in patterns for p in root.glob(pattern)):
        for number, line in enumerate(path.read_text("utf-8").splitlines(), start=1):
            if found := CDN.search(line):
                name = path.relative_to(root).as_posix()
                yield DeclarationError(
                    name, f"line {number}", f"{found[0]} is a CDN. Bundle the file"
                )
