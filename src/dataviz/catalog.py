"""Compile the declarative notebook catalog without importing notebook runtimes."""

import re
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Literal

ROOT = Path(__file__).resolve().parents[2]
PHENOMENOLOGIES = ROOT / "phenomenologies"


@dataclass(frozen=True)
class Event:
    """Each distinct tag in a group identifies a replay or selection."""

    name: str
    group: str
    tag: str


@dataclass(frozen=True)
class Study:
    title: str
    icon: str
    color: str
    center: tuple[float, float] = (10, 0)  # latitude, longitude
    body: str = "earth"
    mode: Literal["events", "stations", "series"] = "events"
    symbol: Literal["dot", "bolt", "diamond", "ring"] = "dot"
    category: str = "Other"
    description: str = ""
    overview: Literal["on", "off", "skip"] = "on"
    sources: tuple[str, ...] = ()
    instruments: tuple[str, ...] = ()
    events: tuple[Event, ...] = ()


def _text(value, key):
    if not isinstance(value, str) or not value.strip() or value.strip() != value:
        raise ValueError(f"expected nonempty {key} without surrounding whitespace")
    return value


def _strings(values, key):
    if not isinstance(values, list):
        raise TypeError(f"{key} must be an array")
    result = [_text(v, key) for v in values]
    if len(set(result)) != len(result):
        raise ValueError(f"duplicate {key}")
    return result


def _fields(table, allowed):
    if not isinstance(table, dict):
        raise TypeError("expected a TOML table")
    if unknown := table.keys() - allowed:
        raise ValueError(f"unknown field(s) {sorted(unknown)}")


def _study(slug: str, doc: dict) -> Study:
    _fields(doc, {f.name for f in fields(Study)})
    for key in ("title", "category", "description", "icon", "color"):
        _text(doc.get(key), key)
    if not re.fullmatch(r"[a-z][a-z0-9_]*", slug) or slug in {
        "overview",
        "analysis",
        "soh",
        "assets",
        "api",
        "phenomenology",
        "layers",
        "storm",
        "earth",
        "sun",
        "sun_earth",
        "tiles",
        "replay",
        "histogram",
        "timeseries",
    }:
        raise ValueError(f"invalid or reserved notebook key {slug!r}")
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", doc["color"]):
        raise ValueError("color must be #RRGGBB")
    if not re.fullmatch(r"[a-z][a-z0-9-]*", doc["icon"]):
        raise ValueError("invalid icon")
    for key, choices in {
        "overview": ("on", "off", "skip"),
        "symbol": ("dot", "bolt", "diamond", "ring"),
        "mode": ("events", "stations", "series"),
        "body": ("earth", "sun"),
    }.items():
        if key in doc and doc[key] not in choices:
            raise ValueError(f"{key} must be one of {choices}")
    if "center" in doc:
        center = doc["center"]
        if (
            not isinstance(center, list)
            or len(center) != 2
            or any(
                type(x) not in (int, float) or not abs(x) <= limit
                for x, limit in zip(center, (90, 180), strict=True)
            )
        ):
            raise ValueError("center must contain valid latitude and longitude")
        doc["center"] = tuple(center)
    doc["instruments"] = tuple(_strings(doc.get("instruments", []), "instruments"))
    primary = "volcanology/reports" if slug == "volcanology" else f"observations/{slug}"
    groups = _strings(doc.get("sources", [primary]), "sources")
    if not groups or groups[0] != primary:
        raise ValueError(f"first source must be {primary}")
    for group in groups:
        if group not in SPECIAL_GROUPS and not re.fullmatch(
            "observations/[a-z][a-z0-9_]*", group
        ):
            raise ValueError(f"unknown source group {group!r}")
    doc["sources"] = tuple(groups)
    events = []
    for row in doc.get("events", []):
        _fields(row, {"name", "group", "tag"})
        for key in ("name", "group", "tag"):
            _text(row.get(key), key)
        if row["group"] not in groups:
            raise ValueError(f"event group {row['group']} must be in sources")
        event = Event(**row)
        if any(item.name == event.name for item in events):
            raise ValueError(f"duplicate event {event.name}")
        events.append(event)
    return Study(**{**doc, "events": tuple(events)})


def load_phenomenologies(path: Path = PHENOMENOLOGIES) -> dict[str, Study]:
    entries = []
    for file in sorted(path.glob("*.toml")):
        try:
            doc = tomllib.loads(file.read_text(encoding="utf-8"))
            order = doc.pop("order", 1000)
            if type(order) is not int:
                raise ValueError("order must be an integer")
            entries.append((order, file.stem, _study(file.stem, doc)))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{file}: {exc}") from exc
    if not entries:
        raise ValueError(f"No phenomenology *.toml under {path}")
    return {slug: study for _, slug, study in sorted(entries)}


SPECIAL_GROUPS = {
    "orbits",
    "stations",
    "storms",
    "operations",
    "solar/flares",
    "solar/regions",
    "solar/forecast",
    "solar/kp",
    "solar/kp_forecast",
    "solar/kp_3h",
    "solar/kp_outlook",
    "volcanology/reports",
    "volcanology/fire",
    "volcanology/earthquake",
}
PAGES = load_phenomenologies()
STUDIES = {k: s for k, s in PAGES.items() if s.sources[0].startswith("observations/")}
# Supplemental observation feeds can be shared without having their own notebook.
OBSERVATIONS = tuple(
    dict.fromkeys(
        group.removeprefix("observations/")
        for study in PAGES.values()
        for group in study.sources
        if group.startswith("observations/")
    )
)


def routes() -> dict[str, Path]:
    notebooks = ROOT / "notebooks"
    paths = {"overview": notebooks / "overview.py"}
    for slug in PAGES:
        file = notebooks / f"{slug}.py"
        paths[slug] = file if file.is_file() else notebooks / "phenomenology.py"
    return paths


def soh_routes() -> dict[str, Path]:
    """Configured engineering notebooks, addressed by stable satellite IDs."""
    from .registry import load_registry

    paths = {}
    for body_id, satellite in load_registry().items():
        configured = satellite.get("soh_notebook")
        path = ROOT / (configured or "notebooks/soh.py")
        if not path.is_file():
            raise FileNotFoundError(
                f"SOH notebook for {body_id} does not exist: {path}"
            )
        paths[body_id] = path
    return paths
