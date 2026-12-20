"""Compile a trusted notebook directory into an ordered application menu."""

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode

from .time_range import Calendar, stamp


@dataclass(frozen=True)
class Notebook:
    id: str
    title: str
    notebook: Path
    toolbar_icon: str = ""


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

    def preference(self, key):
        values = dict(self.values)
        if key == "window" and key not in values:
            return values["from"] + "/" + values["to"]
        return values[key]

    def query(self, *, notebook=False):
        prefix = "ci_" if notebook else ""
        return (
            "?" + urlencode([(prefix + k, v) for k, v in self.values])
            if self.values
            else ""
        )


@dataclass(frozen=True)
class Application:
    title: str
    pages: tuple[Notebook, ...]
    choices: tuple[Choice, ...]
    shell: str = "plain"

    @property
    def home_id(self):
        return "overview" if self.shell == "atlas" else self.pages[0].id

    def state(self, params, preferences=None):
        values = []
        for choice in self.choices:
            saved = (preferences or {}).get(choice.key) if choice.persist else None
            values.extend(choice.resolve(params, saved))
        return State(tuple(values))

    def select(self, current, key, value):
        values = dict(current.values)
        choice = next((c for c in self.choices if c.key == key), None)
        if choice is None:
            raise KeyError(key)
        if choice.calendar:
            values.pop("from", None)
            values.pop("to", None)
        return self.state({**values, key: value})


def load_app(path="constellation-insights.toml"):
    path = Path(path).resolve()
    table = tomllib.loads(path.read_text(encoding="utf-8")).get("app")

    def check(item, fields, location):
        if not isinstance(item, dict) or item.keys() != set(fields):
            raise ValueError(f"{path}: {location} requires exactly {', '.join(fields)}")
        for field in fields:
            value = item[field]
            if field not in ("pages", "options") and (
                not isinstance(value, str) or not value.strip()
            ):
                raise ValueError(f"{path}: {location}.{field} requires text")

    fields = table.pop("state", {}) if isinstance(table, dict) else {}
    shell = table.pop("shell", "plain") if isinstance(table, dict) else "plain"
    if shell not in ("plain", "atlas"):
        raise ValueError(f"{path}: app.shell must be plain or atlas")
    check(table, ("title", "pages"), "app")
    if not isinstance(fields, dict):
        raise TypeError(f"{path}: app.state must be a table")
    choices = []
    for name, item in fields.items():
        if not re.fullmatch("[a-z][a-z0-9_]*", name):
            raise ValueError(f"{path}: invalid state key {name!r}")
        if not isinstance(item, dict):
            raise TypeError(f"{path}: app.state.{name} must be a table")
        kind = item.pop("kind", "choice")
        if kind == "time_range":
            if name != "window" or "from" in fields or "to" in fields:
                raise ValueError(
                    f"{path}: time_range uses window and reserves from and to"
                )
            start, end = item.pop("start", None), item.pop("end", None)
        elif kind != "choice":
            raise ValueError(f"{path}: unknown control kind for app.state.{name}")
        persist = item.pop("persist", False)
        if not isinstance(persist, bool):
            raise TypeError(f"{path}: app.state.{name}.persist requires true or false")
        check(item, ("label", "options", "default"), f"app.state.{name}")
        options = item["options"]
        if (
            not isinstance(options, list)
            or not all(isinstance(v, str) and v.strip() for v in options)
            or len(options) != len(set(options))
            or item["default"] not in options
        ):
            raise ValueError(
                f"{path}: app.state.{name} needs unique options including its default"
            )
        calendar = None
        if kind == "time_range":
            try:
                calendar = Calendar.create(start, end, options)
            except (ValueError, OverflowError) as exc:
                raise ValueError(f"{path}: app.state.{name}: {exc}") from exc
        choices.append(
            Choice(
                name, item["label"], tuple(options), item["default"], persist, calendar
            )
        )
    if not isinstance(table["pages"], list) or not table["pages"]:
        raise ValueError(f"{path}: declare at least one [[app.pages]]")
    pages = []
    for index, entry in enumerate(table["pages"]):
        icon = entry.pop("toolbar_icon", None) if isinstance(entry, dict) else None
        if icon is not None and (
            not isinstance(icon, str) or not re.fullmatch("[a-z][a-z0-9-]*", icon)
        ):
            raise ValueError(
                f"{path}: app.pages[{index}].toolbar_icon requires an icon name"
            )
        check(entry, ("id", "title", "notebook"), f"app.pages[{index}]")
        key = entry["id"]
        if not re.fullmatch("[a-z][a-z0-9_-]*", key):
            raise ValueError(f"{path}: invalid page id {key!r}")
        if shell == "atlas" and key == "overview":
            raise ValueError(f"{path}: overview is reserved for the globe")
        file = (path.parent / entry["notebook"]).resolve()
        if (
            not file.is_relative_to(path.parent)
            or file.suffix != ".py"
            or not file.is_file()
        ):
            raise ValueError(
                f"{path}: {key} requires a Python notebook inside the project"
            )
        if any(p.id == key or p.notebook == file for p in pages):
            raise ValueError(f"{path}: duplicate page or notebook for {key}")
        pages.append(Notebook(key, entry["title"], file, icon or ""))
    return Application(table["title"], tuple(pages), tuple(choices), shell)
