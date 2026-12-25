"""Project one snapshot's bodies, operational readbacks and science layers."""

import logging
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import datetime
from importlib import import_module
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd
import xarray as xr

from constellation_insights.config.catalog import PAGES
from constellation_insights.config.declare import OWN_DATA
from constellation_insights.config.registry import load_registry
from constellation_insights.geography.outlines import hull
from constellation_insights.science.missions import mission_profile

if TYPE_CHECKING:
    from constellation_insights.config.application import OverviewLayer
    from constellation_insights.config.declare import Platform

    from .storage.store import Atlas


def _latest(atlas: Atlas) -> dict:
    """Keep one latest sample for each independent measurement or register."""
    operations = atlas.operations()
    if operations is None:
        return {}
    latest = {}
    for row in operations.to_dataframe().to_dict("records"):
        body = row.pop("body")
        code = row.pop("instrument")
        row["time"] = row["time"].isoformat() + "Z"
        # Snapshots from before worded readings have no such column.
        if text := row.pop("text", ""):
            row |= {"value": None, "text": text}
        latest.setdefault((body, code), {})[(row["metric"], row["register"])] = row
    return {key: list(samples.values()) for key, samples in latest.items()}


def attach_operations(atlas: Atlas, satellites: list[dict]) -> None:
    """Enrich the UI projection only. Raw mission metadata remains unchanged."""
    latest = _latest(atlas)
    if not latest:
        return
    for sat in satellites:
        key = sat["id"]
        sat["health"] = latest.get((key, ""), [])
        sensors = sat["mission"]["instruments"]
        sat["mission"] = {
            **sat["mission"],
            "instruments": [
                {**s, "calibration": latest.get((key, s["code"]), [])} for s in sensors
            ],
        }


def _sites(ds: xr.Dataset) -> list[dict]:
    """Inventory and station streams both expose one location per fixed body."""
    if "station" in ds.coords:
        ids = ds.station.values.tolist()
        labels = [
            f"{code} · {name}" for code, name in zip(ids, ds.name.values, strict=True)
        ]
    else:
        labels = ds.label.values.tolist()
        ids = ds.body.values.tolist() if "body" in ds.coords else labels
    points = {}
    for code, label, lat, lon in zip(
        ids, labels, ds.lat.values, ds.lon.values, strict=True
    ):
        points[code] = {
            "id": code,
            "label": label,
            "lat": float(lat),
            "lon": float(lon),
        }
    return list(points.values())


def ground_groups(atlas: Atlas) -> list[dict]:
    inventory = atlas.read("stations")
    systems = inventory.attrs.get("systems")
    if systems is None:  # snapshots from before the ground registry
        systems = load_registry().ground
    latest = _latest(atlas)
    groups = []
    for system in systems:
        key = system["source"]
        data = inventory if key == "stations" else atlas.read(key)
        records = _sites(data)
        if latest:
            for site in records:
                body = site["id"]
                site["health"] = latest.get((body, ""), [])
                site["instruments"] = [
                    {**sensor, "calibration": latest.get((body, sensor["code"]), [])}
                    for sensor in system["instruments"]
                ]
        groups.append(
            {
                "source_url": data.attrs.get("source_url", ""),
                **system,
                "records": records,
            }
        )
    return groups


def bodies(atlas: Atlas) -> list[dict]:
    """A common body catalog for sensor selection and cross-constellation analysis."""
    fleet = [
        {**s, "mission": mission_profile(s)}
        for s in atlas.read("orbits").attrs["catalog"]
    ]
    attach_operations(atlas, fleet)
    result = [
        {
            "kind": "satellite",
            "id": sat["id"],
            "name": sat["name"],
            "group": sat.get("group"),
            "agency": sat.get("agency"),
            "phenomena": sat.get("phenomena", []),
            "instruments": sat["mission"]["instruments"],
            "health": sat.get("health", []),
        }
        for sat in fleet
    ]
    for group in ground_groups(atlas):
        result.extend(
            {
                **site,
                "kind": "ground",
                "name": site["label"],
                "group": group["name"],
                "agency": group["agency"],
                "phenomena": group["phenomena"],
                "instruments": site.get("instruments", group["instruments"]),
                "health": site.get("health", []),
            }
            for site in group["records"]
        )
    return result


def _summit_notices(reports: xr.Dataset) -> xr.Dataset:
    """A marker represents a notice for a volcano, not an eruption."""
    sites = {site["id"]: site for site in reports.attrs["volcanoes"]}
    locations = [sites[key] for key in reports.volcano.values]
    return xr.Dataset(
        data_vars={
            "value": ("obs", np.ones(len(locations), dtype=int)),
            "label": (
                "obs",
                [
                    f"{site['name']} · {title}"
                    for site, title in zip(locations, reports.title.values, strict=True)
                ],
            ),
            "url": ("obs", reports.url.values),
        },
        coords={
            "time": ("obs", reports.time.values),
            "lat": ("obs", [site["lat"] for site in locations]),
            "lon": ("obs", [site["lon"] for site in locations]),
        },
        attrs={
            "title": "Volcano notices",
            "agency": "USGS",
            "description": "Publication times of USGS notices at associated summits. Notices include routine updates.",
            "unit": "notice",
            "variable": "Volcano notice",
            "source_url": reports.attrs["source_url"],
        },
    )


def overview_layers(atlas: Atlas):
    """Omitted groups stay queryable in analysis and their own notebook."""
    from .plots import Layer

    for slug, study in PAGES.items():
        if study.overview == "skip":
            continue
        if slug == "volcanology":
            reports = atlas.volcano_reports()
            if reports is None:
                continue
            data = _summit_notices(reports)
        else:
            data = atlas.study(slug)
        yield Layer(slug, data, study, visible=study.overview == "on")


def fleet(selected: Mapping[str, Platform], tracked: list[dict]):
    """Describe the app's satellites and join the published tracks by NORAD ID.

    Return those with a track and those without one, both in the app's order.
    """
    tracks = {sat["id"]: sat for sat in tracked}
    found, missing = [], []
    for id, platform in selected.items():
        sensors = [asdict(sensor) for sensor in platform.instruments]
        sat = {
            **tracks.get(id, {}),
            "id": id,
            "name": platform.name,
            "group": platform.group_name,
            "agency": platform.agency,
            "color": platform.color,
            "aliases": list(platform.aliases),
            "instruments": [sensor["code"] for sensor in sensors],
            "model": platform.model,
            "mission": {
                "summary": platform.summary,
                "url": platform.url,
                "instruments": sensors,
            },
        }
        (found if id in tracks else missing).append(sat)
    return found, missing


def _ms(text: str) -> int:
    return round(datetime.fromisoformat(text).timestamp() * 1000)


def overview_layer(atlas: Atlas, layer: OverviewLayer):
    """A layer of the Overview, from the study's own data.py or the publication."""
    return (StudyLayer if layer.product.source == OWN_DATA else ProductLayer)(
        atlas, layer
    )


@dataclass(frozen=True)
class ProductLayer:
    """One declared product of a phenomenology, read from a finished publication."""

    atlas: Atlas
    layer: OverviewLayer

    @property
    def key(self) -> str:
        return self.layer.product.id

    def model(self, start: int, end: int) -> dict:
        product = self.layer.product
        read = self._outlines if product.geometry == "outlines" else self._points
        source, rows, coverage = read(start, end) or (
            {
                "title": product.title,
                "agency": "",
                "source_url": "",
                "description": "Not in this publication.",
                "variable": product.title,
                "unit": "",
            },
            [],
            [],
        )
        return {
            "key": product.id,
            "study": product.phenomenology,
            "title": product.title,
            "color": product.color,
            "icon": product.icon,
            "symbol": product.symbol,
            "mode": product.mode,
            "geometry": product.geometry,
            "visible": self.layer.visible,
            "available": bool(rows if coverage is None else coverage),
            "coverage": coverage,
            "source": source,
            "rows": rows,
        }

    def _points(self, start, end):
        from .plots import rows_between

        product = self.layer.product
        data = self.atlas._optional(product.source)
        if data is None:
            return None
        if product.source == "volcanology/reports":
            data = _summit_notices(data)
        # Only a complete catalog can tell that nothing happened.
        coverage = None
        if product.complete:
            coverage = (
                [[part["start"], part["end"]] for part in self.atlas.period["coverage"]]
                if self.atlas.period
                else [[start, end]]
            )
        return data.attrs, rows_between(data, start, end), coverage

    def _outlines(self, start, end):
        # An event keeps its identity, count and shape when the chosen range cuts
        # through it, so read the publication instead of the rows in the range.
        if not self.atlas.period:
            return self._events(self.atlas, start, end, end)
        rows, windows, source = {}, set(), None
        for left, right, atlas in self.atlas.parts:
            begin = max(start, round(left.timestamp() * 1000))
            stop = min(self.atlas.period["end"], round(right.timestamp() * 1000))
            if begin >= stop:
                continue
            result = self._events(atlas, begin, min(end, stop - 1), stop)
            if result:
                source, events, coverage = result
                rows.update((row["key"], row) for row in events)
                windows.update(map(tuple, coverage))
        if source:
            return (
                source,
                sorted(rows.values(), key=lambda row: row["time"]),
                [list(pair) for pair in sorted(windows)],
            )
        return None

    def _events(self, atlas, start, end, stop):
        from .storage.samples import PRACTICE_STORMS

        name, version = self.layer.product.source.removeprefix("derived/").split("@")
        try:
            data = atlas.derived(name, version=version)
        except KeyError:
            return None
        run = data.attrs["product"]
        # A result covers exactly the windows that its input covered.
        excluded = PRACTICE_STORMS if atlas.publication.get("live") else ()
        windows = {
            (max(start, _ms(case["start"])), min(stop, _ms(case["end"])))
            for case in atlas.read(run["inputs"]["flashes"]).attrs["storms"]
            if case["id"] not in excluded
        }
        rows = []
        for event in data.attrs["storms"]:
            if event["source_region"] in excluded:
                continue
            first, last = _ms(event["first_flash"]), _ms(event["last_flash"])
            if first > end or last < start:
                continue
            members = data.isel(obs=data.storm.values == event["id"])
            shape = hull(members.lat.values.tolist(), members.lon.values.tolist())
            rows.append(
                {
                    "key": event["id"],
                    "time": first,
                    "end": last,
                    "value": event["flash_count"],
                    "label": event["title"],
                    "lat": event["center"][0],
                    "lon": event["center"][1],
                    "outline": [[round(a, 4), round(b, 4)] for a, b in shape],
                }
            )
        source = {
            key: value
            for key, value in data.attrs.items()
            if key not in {"storms", "product", "source_flash_count"}
        }
        source |= {"variable": "Flashes", "unit": "flashes", "run": run["key"]}
        rows.sort(key=lambda row: row["time"])
        return source, rows, [list(w) for w in sorted(windows) if w[0] < w[1]]


_SOURCE = ("title", "agency", "source_url", "description", "variable", "unit")


@dataclass(frozen=True)
class StudyLayer(ProductLayer):
    """A product that its study reads. The publication only supplies the range.

    ``layer(name, start, end)`` in the study's data.py returns a data frame with
    ``time``, ``lat``, ``lon``, ``value`` and ``label``, and optionally ``url``.
    """

    def _points(self, start, end):
        product = self.layer.product
        study, name = product.id.split(".")
        # Milliseconds include both ends. A study gets an exclusive end.
        first, last = (pd.Timestamp(t, unit="ms", tz="UTC") for t in (start, end + 1))
        source = dict.fromkeys(_SOURCE, "") | {"title": product.title}
        try:
            data = import_module(f"notebooks.phenomenologies.{study}.data")
            table = data.layer(name, first.to_pydatetime(), last.to_pydatetime())
            rows = _table_rows(table, first, last)
        except Exception:
            # One unreachable source must not take the globe away.
            logging.getLogger("uvicorn.error").exception("%s not read", product.id)
            source["description"] = "This source could not be read."
            return source, [], None
        source |= {"variable": product.title}
        source |= {k: str(v) for k, v in table.attrs.items() if k in _SOURCE}
        return source, rows, [[start, end]] if product.complete else None


def _table_rows(table, first, last):
    needed = ["time", "lat", "lon", "value", "label"]
    if missing := [name for name in needed if name not in table]:
        raise ValueError(f"layer() returned no {', '.join(missing)}")
    rows = table[needed + (["url"] if "url" in table else [])].copy()
    rows["time"] = pd.to_datetime(rows.time, utc=True)
    rows = rows[(rows.time >= first) & (rows.time < last)]
    rows = rows.dropna(subset=needed).sort_values("time", kind="stable")
    rows["time"] = rows.time.dt.as_unit("ms").astype("int64")
    if "url" in rows:
        rows["url"] = rows.url.fillna("")
    return rows.to_dict("records")
