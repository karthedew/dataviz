"""Compile self-contained constellation packages. Only the standard library is
needed here so the isolated orbit collector uses the same schema as the app.
"""

import re
import tomllib
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from .catalog import PAGES, ROOT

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


def _fields(table, allowed):
    if not isinstance(table, dict):
        raise TypeError("expected a TOML table")
    if unknown := table.keys() - allowed:
        raise ValueError(f"unknown field(s) {sorted(unknown)}")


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
    if unknown := set(pages) - PAGES.keys():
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
            if page not in PAGES:
                raise ValueError(f"unknown notebook page {page!r}")
            params = item.get("params", {})
            if not isinstance(params, dict) or any(
                not k.strip() or type(v) not in (int, str) for k, v in params.items()
            ):
                raise ValueError(
                    "notebook params must map names to strings or integers"
                )
            destination = {"page": page, "query": urlencode(sorted(params.items()))}
            title = item.get("title", PAGES[page].title)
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


def _compile(doc):
    _fields(doc, _SHARED | {"order", "color", "satellites"})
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
    sensors = doc.get("instruments", {})
    if not isinstance(sensors, dict):
        raise TypeError("instruments must be a table of sensor codes")
    for code, info in sensors.items():
        _text(code, "instrument code")
        _fields(info, {"name", "description", "aliases"})
        for k in ("name", "description"):
            _text(info.get(k), f"instruments.{code}.{k}")
        _strings(info.get("aliases", []), "instrument aliases")
    members = doc.get("satellites")
    if not isinstance(members, dict) or not members:
        raise ValueError("expected at least one [satellites.NORAD_ID] table")
    for key, sat in members.items():
        if not re.fullmatch("[1-9][0-9]{0,8}", key):
            raise ValueError(f"invalid NORAD ID {key!r}")
        _fields(sat, _SHARED | {"aliases", "summary", "url"})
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


def load_registry(path: Path = REGISTRY) -> dict[str, dict]:
    """Discover packages in a deterministic order and reject ambiguous joins."""
    groups, names, ids = set(), set(), set()
    packages = []
    for file in sorted(path.glob("*/constellation.toml")):
        try:
            doc = tomllib.loads(file.read_text(encoding="utf-8"))
            members = list(_compile(doc))
            group = doc["name"].casefold()
            if group in groups:
                raise ValueError(f"duplicate group {group}")
            groups.add(group)
            for sat in members:
                if sat["id"] in ids:
                    raise ValueError(f"duplicate NORAD ID {sat['id']}")
                ids.add(sat["id"])
                for name in (sat["name"], *sat["aliases"]):
                    if name.casefold() in names:
                        raise ValueError(f"duplicate name or alias {name}")
                    names.add(name.casefold())
            packages.append((doc.get("order", 1000), group, members))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{file}: {exc}") from exc
    if not packages:
        raise ValueError(f"No */constellation.toml under {path}")
    if ambiguous := names & ids:
        raise ValueError(f"Name or alias conflicts with NORAD ID {sorted(ambiguous)}")
    return {s["id"]: s for _, _, members in sorted(packages) for s in members}


def apply_registry(doc: dict, registry: dict[str, dict]) -> dict:
    """Rebind archived tracks by NORAD ID. Never guess a missing trajectory."""
    tracks = {sat["id"]: sat for sat in doc["satellites"]}
    if len(tracks) != len(doc["satellites"]):
        raise ValueError("Duplicate satellite ID")
    if missing := registry.keys() - tracks.keys():
        raise ValueError(
            f"Missing tracks {sorted(missing)}. Refresh the orbit feed first."
        )
    members = []
    for key, entry in registry.items():
        track = tracks[key]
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
