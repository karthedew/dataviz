"""Compile self-contained constellation packages. Only the standard library is
needed here so the isolated orbit collector uses the same schema as the app.
"""

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from .catalog import CATALOG, ROOT, STUDIES, _fields, _strings, _text
from .instruments import https_url, instrument_slug, legacy_slug

REGISTRY = ROOT / "constellations"
_SHARED = {
    "agency",
    "phenomena",
    "feed",
    "name",
    "model",
    "instruments",
    "related_notebooks",
}
_DIMENSIONS = {
    "width": (1, 6),
    "height": (1, 6),
    "depth": (1, 6),
    "panel_height": (0.5, 5),
    "primary_radius": (0.1, 2),
    "secondary_radius": (0.1, 2),
    "dish_radius": (0.1, 2),
}


def _model(table):
    _fields(
        table, {*_DIMENSIONS, "deck", "panels", "wings", "side_sensor", "dark_body"}
    )
    if table.get("deck", "imager") not in ("imager", "boom", "radar"):
        raise ValueError("model.deck must be imager, boom or radar")
    for key in ("dark_body", "side_sensor"):
        if not isinstance(table.get(key, False), bool):
            raise TypeError(f"model.{key} must be boolean")
    for key, maximum in (("panels", 12), ("wings", 2)):
        value = table.get(key, 1)
        if type(value) is not int or not 1 <= value <= maximum:
            raise ValueError(f"model.{key} must be an integer from 1 to {maximum}")
    for key, (lo, hi) in _DIMENSIONS.items():
        value = table.get(key, lo)
        if type(value) not in (int, float) or not lo <= value <= hi:
            raise ValueError(f"model.{key} must be in [{lo}, {hi}]")
    return table


def _phenomena(values):
    pages = _strings(values, "phenomena")
    if unknown := set(pages) - CATALOG.keys():
        raise ValueError(f"unknown phenomenon {sorted(unknown)}")
    return pages


def _related(values):
    """Resolve notebook destinations independently of the observing capabilities."""
    if not isinstance(values, list):
        raise TypeError("related_notebooks must be an array")
    links = []
    seen = set()
    for item in values:
        if isinstance(item, str):
            item = {"page": item}
        _fields(item, {"page", "params", "title", "url"})
        if "url" in item:
            _fields(item, {"title", "url"})
            url = _text(item["url"], "notebook URL")
            parsed = urlsplit(url)
            if (
                parsed.scheme != "https"
                or not parsed.hostname
                or parsed.username is not None
                or "\\" in url
                or any(c.isspace() for c in url)
            ):
                raise ValueError("notebook URL must be HTTPS without credentials")
            destination = {"url": url}
            title = item.get("title")
        else:
            page = _text(item.get("page"), "notebook page")
            if page not in CATALOG:
                raise ValueError(f"unknown notebook page {page!r}")
            params = item.get("params", {})
            if not isinstance(params, dict) or any(
                not k.strip() or type(v) not in (int, str) for k, v in params.items()
            ):
                raise ValueError(
                    "notebook params must map names to strings or integers"
                )
            destination = {"page": page, "query": urlencode(sorted(params.items()))}
            title = item.get("title", CATALOG[page].title)
        key = tuple(destination.items())
        if key in seen:
            raise ValueError("duplicate related notebook")
        seen.add(key)
        links.append({**destination, "title": _text(title, "notebook title")})
    return links


def _feed(value):
    query = _text(value, "feed")
    if not re.fullmatch(r"GROUP=[\w-]+|CATNR=[1-9][0-9]{0,8}", query, re.ASCII):
        raise ValueError(f"invalid CelesTrak feed {query!r}")
    return query


def _soh_notebook(value):
    path = _text(value, "soh_notebook")
    if not re.fullmatch(r"notebooks/soh/[a-z][a-z0-9_]*/notebook\.py", path):
        raise ValueError(
            "soh_notebook must be a path like notebooks/soh/goes_19/notebook.py"
        )
    return path


def _instruments(doc):
    sensors = doc.get("instruments", {})
    if not isinstance(sensors, dict):
        raise TypeError("instruments must be a table of sensor codes")
    declared, slugs = {}, set()
    for code, info in sensors.items():
        _text(code, "instrument code")
        _fields(info, {"name", "slug", "description", "url", "aliases"})
        _text(info.get("name"), f"instruments.{code}.name")
        slug = instrument_slug(info.get("slug", legacy_slug(code)))
        if slug in slugs:
            raise ValueError(f"duplicate instrument slug {slug!r}")
        slugs.add(slug)
        description = (
            _text(info["description"], f"instruments.{code}.description")
            if "description" in info
            else ""
        )
        url = https_url(info["url"]) if "url" in info else ""
        _strings(info.get("aliases", []), "instrument aliases")
        declared[code] = {**info, "slug": slug, "description": description, "url": url}
    return declared


def _ground(doc):
    _fields(doc, {"name", "agency", "order", "ground", "phenomena", "instruments"})
    sites = doc["ground"]
    _fields(sites, {"description", "source", "url"})
    source = _text(sites.get("source"), "ground.source")
    if source != "stations" and source not in {
        study.sources[0] for study in STUDIES.values() if study.mode == "stations"
    }:
        raise ValueError(
            "ground.source must be stations or a station observation group"
        )
    pages = _phenomena(doc.get("phenomena", []))
    if not pages or not (sensors := _instruments(doc)):
        raise ValueError("ground systems require phenomena and instruments")
    return {
        "name": _text(doc["name"], "name"),
        "agency": _text(doc.get("agency"), "agency"),
        "description": _text(sites.get("description"), "ground.description"),
        "url": https_url(sites["url"]) if "url" in sites else "",
        "source": source,
        "study": pages[0],
        "phenomena": pages,
        "instruments": [{"code": code, **info} for code, info in sensors.items()],
    }


def _compile(doc):
    _fields(doc, _SHARED | {"order", "color", "satellites", "platforms", "enabled"})
    if not isinstance(doc.get("enabled", True), bool):
        raise TypeError("enabled must be boolean")
    group = _text(doc.get("name"), "name")
    agency = _text(doc.get("agency"), "agency")
    if type(doc.get("order", 0)) is not int:
        raise ValueError("order must be an integer")
    color = doc.get("color")
    if "color" in doc and not re.fullmatch(r"#[\da-fA-F]{6}", _text(color, "color")):
        raise ValueError("color must be #RRGGBB")
    model = _model(doc.get("model", {}))
    default_pages = _phenomena(doc.get("phenomena", []))
    default_links = (
        _related(doc["related_notebooks"]) if "related_notebooks" in doc else None
    )
    default_feed = _feed(doc["feed"]) if "feed" in doc else None
    sensors = _instruments(doc)
    members = doc.get("satellites")
    if not isinstance(members, dict) or not members:
        raise ValueError("expected at least one [satellites.NORAD_ID] table")
    for key, sat in members.items():
        if not re.fullmatch("[1-9][0-9]{0,8}", key):
            raise ValueError(f"invalid NORAD ID {key!r}")
        _fields(sat, _SHARED | {"aliases", "summary", "url", "soh_notebook"})
        name = _text(sat.get("name"), f"satellites.{key}.name")
        feed = _feed(sat["feed"]) if "feed" in sat else default_feed or f"CATNR={key}"
        if feed.startswith("CATNR=") and feed != f"CATNR={key}":
            raise ValueError(f"invalid CelesTrak feed {feed!r} for {name}")
        pages = _phenomena(sat["phenomena"]) if "phenomena" in sat else default_pages
        links = (
            _related(sat["related_notebooks"])
            if "related_notebooks" in sat
            else default_links
        )
        codes = _strings(sat.get("instruments", list(sensors)), "instruments")
        if missing := set(codes) - sensors.keys():
            raise ValueError(f"undeclared instruments {sorted(missing)}")
        if pages and not codes:
            raise ValueError(
                f"{name} needs at least one instrument for science observations"
            )
        summary = url = ""
        if "summary" in sat or "url" in sat:
            summary = _text(sat.get("summary"), "summary")
            url = _text(sat.get("url"), "url")
            parsed = urlsplit(url)
            if (
                parsed.scheme != "https"
                or not parsed.hostname
                or any(c.isspace() for c in url)
            ):
                raise ValueError("mission URL must be HTTPS")
        yield {
            "id": key,
            "name": name,
            "group": group,
            "feed": feed,
            "agency": _text(sat.get("agency", agency), "agency"),
            "phenomena": pages,
            "related_notebooks": _related(pages) if links is None else links,
            "soh_notebook": _soh_notebook(sat["soh_notebook"])
            if "soh_notebook" in sat
            else None,
            "instruments": codes,
            "aliases": _strings(sat.get("aliases", []), "platform aliases"),
            "color": color,
            "model": model | _model(sat.get("model", {})),
            "mission": {
                "summary": summary,
                "url": url,
                "instruments": [{"code": code, **sensors[code]} for code in codes],
            },
        }


@dataclass(frozen=True)
class Registry(Mapping[str, dict]):
    """Keep orbit-only collectors indexed by NORAD ID and fixed sites separate."""

    satellites: dict[str, dict]
    ground: tuple[dict, ...]

    def __getitem__(self, key: str) -> dict:
        return self.satellites[key]

    def __iter__(self):
        return iter(self.satellites)

    def __len__(self):
        return len(self.satellites)


def load_registry(path: Path = REGISTRY, *, enabled: bool = True) -> Registry:
    """Discover packages in a deterministic order and reject ambiguous joins.

    Packages with `enabled = false` are still validated. They are neither
    collected nor shown, and `enabled=False` returns only those.
    """
    groups, names, ids = set(), set(), set()
    packages, fixed, sources = [], [], set()
    found = False
    for file in sorted(path.glob("*/constellation.toml")):
        try:
            doc = tomllib.loads(file.read_text(encoding="utf-8"))
            # L1 craft and ground networks have no track. declare.py reads them.
            if "platforms" in doc and not doc.keys() & {"satellites", "ground"}:
                continue
            group = _text(doc.get("name"), "name").casefold()
            if group in groups:
                raise ValueError(f"duplicate group {group}")
            groups.add(group)
            if "ground" in doc:
                system = _ground(doc)
                order = doc.get("order", 1000)
                if type(order) is not int:
                    raise ValueError("order must be an integer")
                if system["source"] in sources:
                    raise ValueError(f"duplicate ground source {system['source']}")
                sources.add(system["source"])
                fixed.append((order, group, system))
                continue
            members = list(_compile(doc))
            for sat in members:
                if sat["id"] in ids:
                    raise ValueError(f"duplicate NORAD ID {sat['id']}")
                ids.add(sat["id"])
                for name in (sat["name"], *sat["aliases"]):
                    if name.casefold() in names:
                        raise ValueError(f"duplicate name or alias {name}")
                    names.add(name.casefold())
            found = True
            if doc.get("enabled", True) is enabled:
                packages.append((doc.get("order", 1000), group, members))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{file}: {exc}") from exc
    if not found:
        raise ValueError(f"No */constellation.toml under {path}")
    if enabled and not packages:
        raise ValueError(f"Every constellation under {path} is disabled")
    if ambiguous := names & ids:
        raise ValueError(f"Name or alias conflicts with NORAD ID {sorted(ambiguous)}")
    return Registry(
        {s["id"]: s for _, _, members in sorted(packages) for s in members},
        tuple(system for _, _, system in sorted(fixed)),
    )


def apply_registry(doc: dict, registry: Mapping[str, dict]) -> dict:
    """Rebind archived tracks by NORAD ID. A satellite without one is left out."""
    tracks = {sat["id"]: sat for sat in doc["satellites"]}
    if len(tracks) != len(doc["satellites"]):
        raise ValueError("Duplicate satellite ID")
    if not registry.keys() & tracks.keys():
        raise ValueError(
            f"Missing tracks {sorted(registry)}. Refresh the orbit feed first."
        )
    members = []
    for key, entry in registry.items():
        if not (track := tracks.get(key)):
            continue
        if str(track["elements"]["NORAD_CAT_ID"]) != key:
            raise ValueError(f"Orbit elements disagree with NORAD ID {key}")
        members.append(
            {
                **entry,
                **{
                    k: track[k]
                    for k in ("source_url", "epoch", "elements", "positions")
                },
            }
        )
    return {**doc, "satellites": members}
