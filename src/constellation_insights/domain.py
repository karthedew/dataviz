"""Project one snapshot's bodies, operational readbacks and science layers."""

from typing import TYPE_CHECKING

import numpy as np
import xarray as xr

from .catalog import PAGES
from .missions import mission_profile
from .registry import load_registry

if TYPE_CHECKING:
    from .store import Atlas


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
