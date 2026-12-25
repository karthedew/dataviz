"""Compile a trusted notebook directory into an ordered application menu."""

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlencode

from ..notebook_state.time_range import Calendar, stamp
from .views import Views, studio_views

if TYPE_CHECKING:
    from .declare import GeoProduct, Platform


@dataclass(frozen=True)
class Notebook:
    id: str
    title: str
    notebook: Path
    toolbar_icon: str = ""
    views: Views | None = None


@dataclass(frozen=True)
class OverviewLayer:
    product: GeoProduct
    visible: bool


@dataclass(frozen=True)
class Catalog(Mapping[str, "Platform"]):
    """The selected satellites by NORAD ID, in the app's order."""

    members: tuple[Platform, ...] = ()
    root: Path | None = None

    def __getitem__(self, id):
        for member in self.members:
            if member.id == id:
                return member
        raise KeyError(id)

    def __iter__(self):
        return (member.id for member in self.members)

    def __len__(self):
        return len(self.members)

    def __hash__(self):
        # A member holds its model as a dict, which has no hash of its own.
        return hash((self.root, tuple(self)))

    def notebook(self, id) -> Path | None:
        """The reviewed State of Health notebook, if the satellite has one."""
        path = self[id].soh_notebook
        return (self.root / path).resolve() if path else None

    def resolve(self, name) -> str | None:
        """Find the NORAD ID behind a name, alias or ID."""
        wanted = str(name).casefold()
        for member in self.members:
            names = (member.id, member.name, *member.aliases)
            if wanted in {known.casefold() for known in names}:
                return member.id
        return None


@dataclass(frozen=True)
class Choice:
    key: str
    label: str
    options: tuple[str, ...]
    default: str
    persist: bool = False
    calendar: Calendar | None = None

    def supplied(self, params):
        return self.key in params or (
            self.calendar is not None and "from" in params and "to" in params
        )

    def resolve(self, params, saved):
        if self.calendar:
            if "from" in params or "to" in params:
                start, end = self.calendar.interval(params)
                return (("from", stamp(start)), ("to", stamp(end)))
            if "window" not in params and saved and "/" in saved:
                left, right = saved.split("/", 1)
                try:
                    return self.resolve({"from": left, "to": right}, None)
                except ValueError:
                    # A saved interval can expire when the available dates change.
                    pass
        value = params.get(self.key, saved if saved in self.options else self.default)
        if value not in self.options:
            raise ValueError(f"Unknown option for {self.key}")
        return ((self.key, value),)


@dataclass(frozen=True)
class State:
    values: tuple[tuple[str, str], ...]
    # Selections a study put in the link. The application never interprets them.
    shared: tuple[tuple[str, str], ...] = ()

    def preference(self, key):
        values = dict(self.values)
        if key == "window" and key not in values:
            return values["from"] + "/" + values["to"]
        return values[key]

    def query(self, *, notebook=False, shared=False):
        prefix = "ci_" if notebook else ""
        pairs = [(prefix + k, v) for k, v in self.values]
        if shared:
            pairs += [("sel." + k, v) for k, v in self.shared]
        return "?" + urlencode(pairs) if pairs else ""


def _shared(params):
    """Keep at most eight `sel.<name>` values, each with its optional version."""
    kept = []
    names = 0
    for key in params:
        if names == 8:
            break
        if not re.fullmatch(r"sel\.[a-z][a-z0-9_]{0,199}", key):
            continue
        if not 1 <= len(params[key]) <= 200:
            continue
        names += 1
        for part in (key, key + ".v"):
            if 1 <= len(params.get(part, "")) <= 200:
                kept.append((part.removeprefix("sel."), params[part]))
    return tuple(kept)


@dataclass(frozen=True)
class Application:
    title: str
    pages: tuple[Notebook, ...]
    choices: tuple[Choice, ...]
    shell: str = "plain"
    root: Path | None = None
    satellites: Catalog = Catalog()
    layers: tuple[OverviewLayer, ...] | None = None  # None draws the weekly overview
    overview: str | None = None  # the module that supplies the globe's data

    @property
    def home_id(self):
        return "overview" if self.shell == "atlas" else self.pages[0].id

    def state(self, params, preferences=None):
        values = []
        for choice in self.choices:
            saved = (preferences or {}).get(choice.key) if choice.persist else None
            values.extend(choice.resolve(params, saved))
        return State(tuple(values), _shared(params))

    def select(self, current, key, value):
        values = dict(current.values)
        choice = next((c for c in self.choices if c.key == key), None)
        if choice is None:
            raise KeyError(key)
        if choice.calendar:
            values.pop("from", None)
            values.pop("to", None)
        return replace(self.state({**values, key: value}), shared=current.shared)


def load_app(path="constellation-insights.toml"):
    """Read [app] and raise one error that lists every problem, one per line."""
    path = Path(path).resolve()
    table = tomllib.loads(path.read_text(encoding="utf-8")).get("app")
    root = path.parent
    problems = []

    def fail(at, problem):
        problems.append(f"{path}: {at}: {problem}")

    def report(errors):
        # A declaration names its own file. The others are about this one.
        problems.extend(str(e) if e.file else f"{path}: {e}" for e in errors)

    table = dict(table) if isinstance(table, dict) else {}
    fields = table.pop("state", {})
    shell = table.pop("shell", "plain")
    selected = table.pop("constellations", None)
    atlas = table.pop("atlas", None)
    overview = table.pop("overview", None)
    if shell not in ("plain", "atlas"):
        fail("app.shell", "must be plain or atlas")
    _exact(table, ("title", "pages"), "app", fail)

    if overview is not None:
        if shell != "atlas":
            fail("app.overview", 'requires shell = "atlas"')
        elif not isinstance(overview, str) or not all(
            part.isidentifier() for part in overview.split(".")
        ):
            fail("app.overview", "requires the name of a Python module")
    reserved = {}
    if shell == "atlas":
        reserved["overview"] = "overview is reserved for the globe"
    if selected is not None:
        reserved["soh"] = "soh is reserved for State of Health pages"
        if isinstance(fields, dict) and "satellite" in fields:
            fail("app.state.satellite", "is reserved for State of Health pages")
    choices = _choices(fields, fail)
    pages = _pages(table.get("pages"), root, reserved, fail)

    # A plain project never loads the declaration reader or what it imports.
    satellites, layers = Catalog(), None
    if selected is not None:
        if isinstance(selected, list) and selected:
            from .declare import load_constellations

            members, errors = load_constellations(root, selected)
            satellites = Catalog(members, root)
            report(errors)
        else:
            fail("app.constellations", "requires a list of constellation folders")
    if atlas is not None:
        if shell == "atlas":
            layers = _layers(atlas, root, fail, report)
        else:
            problems.append(f'{path}: app.atlas requires shell = "atlas"')
    if problems:
        raise ValueError("\n".join(problems))
    return Application(
        table["title"], pages, choices, shell, root, satellites, layers, overview
    )


def _exact(item, fields, at, fail):
    """Say whether a table has exactly these fields and text where it needs it."""
    if not isinstance(item, dict) or item.keys() != set(fields):
        fail(at, f"requires exactly {', '.join(fields)}")
        return False
    empty = [
        field
        for field in fields
        if field not in ("pages", "options")
        and not (isinstance(item[field], str) and item[field].strip())
    ]
    for field in empty:
        fail(f"{at}.{field}", "requires text")
    return not empty


def _choices(fields, fail):
    if not isinstance(fields, dict):
        fail("app.state", "must be a table")
        return ()
    choices = []
    for name, entry in fields.items():
        at = f"app.state.{name}"
        if not re.fullmatch("[a-z][a-z0-9_]*", name):
            fail(at, f"invalid state key {name!r}")
            continue
        if not isinstance(entry, dict):
            fail(at, "must be a table")
            continue
        item = dict(entry)
        kind = item.pop("kind", "choice")
        start = end = None
        if kind == "time_range":
            if name != "window" or "from" in fields or "to" in fields:
                fail(at, "time_range uses window and reserves from and to")
                continue
            start, end = item.pop("start", None), item.pop("end", None)
        elif kind != "choice":
            fail(f"{at}.kind", "must be choice or time_range")
            continue
        persist = item.pop("persist", False)
        if not isinstance(persist, bool):
            fail(f"{at}.persist", "requires true or false")
        if not _exact(item, ("label", "options", "default"), at, fail):
            continue
        options = item["options"]
        if (
            not isinstance(options, list)
            or not all(isinstance(v, str) and v.strip() for v in options)
            or len(options) != len(set(options))
            or item["default"] not in options
        ):
            fail(at, "needs unique options including its default")
            continue
        calendar = None
        if kind == "time_range":
            try:
                calendar = Calendar.create(start, end, options)
            except (TypeError, ValueError, OverflowError) as exc:
                fail(at, exc)
                continue
        choices.append(
            Choice(
                name, item["label"], tuple(options), item["default"], persist, calendar
            )
        )
    return tuple(choices)


def _pages(entries, root, reserved, fail):
    if not isinstance(entries, list) or not entries:
        fail("app.pages", "declare at least one [[app.pages]]")
        return ()
    pages = []
    for index, entry in enumerate(entries):
        at = f"app.pages[{index}]"
        item = dict(entry) if isinstance(entry, dict) else entry
        icon = item.pop("toolbar_icon", "") if isinstance(item, dict) else ""
        if not isinstance(icon, str) or (
            icon != "" and not re.fullmatch("[a-z][a-z0-9-]*", icon)
        ):
            fail(f"{at}.toolbar_icon", "requires an icon name")
        if not _exact(item, ("id", "title", "notebook"), at, fail):
            continue
        key = item["id"]
        if not re.fullmatch("[a-z][a-z0-9_-]*", key):
            fail(f"{at}.id", f"invalid page id {key!r}")
            continue
        if key in reserved:
            fail(f"{at}.id", reserved[key])
            continue
        file = (root / item["notebook"]).resolve()
        if not file.is_relative_to(root) or file.suffix != ".py" or not file.is_file():
            fail(f"{at}.notebook", "requires a Python notebook inside the project")
            continue
        if any(p.id == key or p.notebook == file for p in pages):
            fail(at, f"duplicate page or notebook for {key}")
            continue
        try:
            views = studio_views(file)
        except ValueError as exc:
            for problem in str(exc).splitlines():
                fail(key, problem)
            continue
        pages.append(Notebook(key, item["title"], file, icon, views))
    return tuple(pages)


def _layers(atlas, root, fail, report):
    """Match [app.atlas].layers with the products the phenomenologies declare."""
    from .declare import load_products, suggest

    if not isinstance(atlas, dict):
        fail("app.atlas", "must be a table")
        return None
    for key in atlas.keys() - {"layers"}:
        fail(f"app.atlas.{key}", f"unknown key, {suggest(key, ['layers'])}")
    if "layers" not in atlas:
        return None
    if not isinstance(atlas["layers"], list):
        fail("app.atlas.layers", "must be an array of tables")
        return None
    products, errors = load_products(root)
    report(errors)
    layers = []
    for index, entry in enumerate(atlas["layers"]):
        at = f"app.atlas.layers[{index}]"
        if not isinstance(entry, dict) or entry.keys() != {"product", "visible"}:
            fail(at, "requires exactly product, visible")
            continue
        name, visible = entry["product"], entry["visible"]
        if not isinstance(visible, bool):
            fail(f"{at}.visible", "must be true or false")
        product = products.get(name) if isinstance(name, str) else None
        if product is None:
            fail(
                f"{at}.product", f"unknown product {name!r}, {suggest(name, products)}"
            )
        elif product.geometry == "none":
            fail(
                f"{at}.product",
                f"{name} has no Earth position, so Atlas cannot draw it",
            )
        elif any(layer.product.id == name for layer in layers):
            fail(f"{at}.product", f"{name} is already listed")
        else:
            layers.append(OverviewLayer(product, visible))
    return tuple(layers)
