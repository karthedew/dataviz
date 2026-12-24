"""Reusable, self-contained marimo figures and their full-page equivalents."""

import base64
import hashlib
import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass, replace
from typing import Literal

import marimo as mo
import numpy as np
import xarray as xr

from constellation_insights._paths import ASSETS
from constellation_insights.config.catalog import PAGES, STUDIES, Study
from constellation_insights.config.registry import load_registry
from constellation_insights.geography import imagery, places
from constellation_insights.science.missions import mission_profile
from constellation_insights.science.stories import STORY_TITLES, weekly_story

from .storage.store import Atlas

GLOBE_ENGINES = ("vendor/cesium.js", "vendor/cesium-assets.js", "vendor/three.js")
type Center = tuple[float, float] | str | places.Place


def _json(value) -> str:
    return json.dumps(
        value, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).replace("<", r"\u003c")


def _rows(ds: xr.Dataset) -> list[dict]:
    if not ds.sizes["obs"]:
        raise ValueError("Plotting requires at least one observation")
    columns = {
        "value": ds.value.values.tolist(),
        "label": ds.label.values.tolist(),
        "time": ds.time.values.astype("datetime64[ms]").astype("int64").tolist(),
    }
    for field in ("distance_km", "depth_km", "url"):
        if field in ds:
            columns[field] = ds[field].values.tolist()
    if "replayable" in ds:
        columns["platform"] = [
            str(name) if linked else None
            for name, linked in zip(
                ds.platform.values, ds.replayable.values, strict=True
            )
        ]
    if "lat" in ds:
        columns.update(lat=ds.lat.values.tolist(), lon=ds.lon.values.tolist())
    return [
        dict(zip(columns, row, strict=True))
        for row in zip(*columns.values(), strict=True)
    ]


def rows_between(ds: xr.Dataset, start: int, end: int) -> list[dict]:
    """The records from `start` through `end`, in milliseconds, oldest first."""
    times = ds.time.values.astype("datetime64[ms]").astype("int64")
    idx = np.flatnonzero((times >= start) & (times <= end))
    ordered = ds.isel(obs=idx[np.argsort(times[idx], kind="stable")])
    return _rows(ordered) if len(idx) else []


def constellations_in(ds: xr.Dataset) -> dict[str, list[str]]:
    """Group the tracks to display. Saved weeks can still hold switched-off groups."""
    hidden = load_registry(enabled=False)
    groups = {}
    for sat in ds.attrs["catalog"]:
        if sat["id"] not in hidden:
            groups.setdefault(sat["group"], []).append(sat["id"])
    return groups


def _tracks(
    ds: xr.Dataset,
    constellations: Iterable[str] | None = None,
    satellites: Iterable[str] | None = None,
) -> dict:
    attrs = dict(ds.attrs)
    catalog = {s["id"]: s for s in attrs.pop("catalog")}
    # Naming satellites overrides `enabled`, which only concerns collection.
    shown = (
        {key for members in constellations_in(ds).values() for key in members}
        if satellites is None
        else set(satellites)
    )
    ds = ds.isel(satellite=[key in shown for key in ds.satellite.values])
    if constellations is not None:
        wanted = (
            {constellations} if isinstance(constellations, str) else set(constellations)
        )
        groups = [catalog[key]["group"] for key in ds.satellite.values]
        if not wanted or wanted - set(groups):
            raise ValueError(f"Select constellations from {sorted(set(groups))}")
        ds = ds.isel(satellite=[group in wanted for group in groups])
    # Older snapshots stored orbit elements but no mission profiles or shapes.
    legacy = (
        load_registry() if any("mission" not in s for s in catalog.values()) else {}
    )
    xyz = np.stack([ds[k].values for k in ("lon", "lat", "alt")], axis=-1)
    # Keep separate paths on either side of a gap in the retained publications.
    times = ds.time.values.astype("datetime64[ms]").astype("int64")
    breaks = np.flatnonzero(np.diff(times) != attrs["step_seconds"] * 1000) + 1
    if len(breaks):
        attrs["segments"] = [
            {
                "start": int(times[a]),
                "end": int(times[b - 1]),
                "offset": int(a),
                "stop": int(b),
            }
            for a, b in zip([0, *breaks], [*breaks, len(times)], strict=True)
        ]
    attrs["satellites"] = [
        {
            **catalog[key],
            "model": catalog[key].get("model", legacy.get(key, {}).get("model", {})),
            "mission": mission_profile(catalog[key], legacy),
            "positions": track.tolist(),
        }
        for key, track in zip(ds.satellite.values, xyz, strict=True)
    ]
    return attrs


@dataclass(frozen=True)
class Figure:
    model: dict
    height: str = "100dvh"
    atlas: Atlas | None = None

    def document(
        self,
        *,
        assets_url: str | None = None,
        pages: dict | None = None,
        analysis_url: str | None = None,
        snapshot_url: str | None = None,
        notebook_shell: str = "",
    ) -> str:
        """Embed all dependencies for marimo or use the local server's asset cache."""

        def asset(path: str, mime: str) -> str:
            if assets_url:
                return f"{assets_url}/{path}"
            payload = base64.b64encode((ASSETS / path).read_bytes()).decode()
            return f"data:{mime};base64,{payload}"

        kind = self.model["kind"]
        model = self.model
        if analysis_url and (kind in PAGES or kind in {"overview", "soh"}):
            model = {**model, "analysisUrl": analysis_url}
        if snapshot_url and not pages:
            model = {**model, "snapshotUrl": snapshot_url}
        solar = self.model.get("body") == "sun"
        chart = kind in {"histogram", "timeseries"}
        # A standalone notebook cannot navigate out of Studio's sandbox.
        # Give it the sibling views from the same snapshot and route by fragment.
        if self.atlas is not None and not assets_url and pages is None:
            pages = {kind: self.model}
            if kind != "overview":
                pages["overview"] = overview(self.atlas).model
            if kind == "soh":
                # All embedded SOH links use the overview's shared history.
                pages[kind] = {k: v for k, v in self.model.items() if k != "soh"}
            for slug in STUDIES:
                if slug != kind:
                    pages[slug] = dashboard(
                        self.atlas, slug, self.atlas.study(slug)
                    ).model
            if kind != "volcanology":
                pages["volcanology"] = volcanology(self.atlas).model
        earth = bool(pages) or (not chart and not solar and kind != "soh")
        system = kind == "sun_earth"
        names = ["day", "night", "specular", "clouds"] if earth or system else []
        if not chart and (pages or kind != "soh"):
            names.append("stars")
        if solar and kind != "space_weather":
            names.append("sun")
        textures = {k: asset(f"textures/{k}.webp", "image/webp") for k in names}
        if pages or kind == "overview":
            textures["moon"] = asset("textures/moon.jpg", "image/jpeg")
        files = ["atlas.css", "charts.js", "globe.js"]
        if not chart:
            files.extend(["ephemeris.js", "replay.js"])
        if pages or self.model.get("orbits"):
            files.append("ground-track.js")
        globe = system or (earth and kind not in {"volcanology", "storm"})
        if globe:
            files.extend(
                [
                    "vendor/cesium.js",
                    "vendor/cesium-assets.js",
                    "terrain.js",
                    "cesium-globe.js",
                ]
            )
            files.append("vendor/three.js")
            if pages or self.model.get("orbits"):
                files.append("spacecraft.js")
            files.append("space.js")
        if system:
            files.append("solar.js")
        if pages or "studies" in self.model or "storms" in self.model:
            files.extend(["science.css", "science.js"])
        if pages or ("studies" in model and kind != "overview"):
            files.extend(["study-plots.css", "study-plots.js"])
        if pages or "story" in self.model:
            files.extend(["story.css", "story.js"])
        if pages or "storms" in self.model:
            files.append("storms.js")
        if not chart:
            files.extend(["sunlight.css", "sunlight.js"])
        if pages or kind == "volcanology":
            if not globe:
                files.append("terrain.js")
            files.extend(["volcanology.css", "volcanology.js"])
        if pages or kind == "space_weather":
            files.extend(
                [
                    "solar-disk.css",
                    "solar-motion.js",
                    "solar-surface.js",
                    "solar-replay.js",
                    "solar-disk.js",
                    "solar-plots.css",
                    "solar-plots.js",
                ]
            )
        if pages or model.get("products"):
            files.extend(["products.css", "products.js"])
        files.extend(
            [
                "sky.css",
                "insights.css",
                "time-picker.css",
                "time-picker.js",
                "navigation.js",
            ]
        )
        if pages or model.get("soh") or kind == "soh":
            files.extend(["soh.css", "soh.js"])
        if pages or kind in PAGES:
            files.extend(["reports.js", "reports.css"])
        geography = ""
        if earth or system:
            layer = imagery.configuration(served=bool(assets_url))
            months = imagery.blue_marble(served=bool(assets_url))
            geography += f"const regionalImagery={_json(layer)};"
            geography += f"const blueMarble={_json(months)};"
        if earth:
            files.extend(["places.js", "geography.js", "geography.css"])
            data = (ASSETS / "places.json").read_bytes()
            if assets_url:
                revision = hashlib.sha256(data).hexdigest()[:12]
                catalog = _json(f"{assets_url}/places.json?v={revision}")
            else:
                catalog = data.decode().replace("<", r"\u003c")
            geography += f"const placeCatalog={catalog};"
        if notebook_shell:
            files.extend(["notebooks.css", "host.js", "notebooks.js"])
        files.append("app.js")
        if "snapshotUrl" in model:
            files.append("updates.js")
        if earth or system:
            files.insert(0, "tiles.js")
        if earth:
            files = ["vendor/leaflet.css", "vendor/leaflet.js", *files]
            if (ASSETS / "borders.js").exists():
                files.insert(2, "borders.js")
        tags = []
        deferred = []
        for path in files:
            css = path.endswith(".css")
            if assets_url:
                revision = hashlib.sha256((ASSETS / path).read_bytes()).hexdigest()[:12]
                url = f"{assets_url}/{path}?v={revision}"
                # A page that opens on a notebook never needs the globe engines.
                if notebook_shell and path in GLOBE_ENGINES:
                    deferred.append(url)
                    continue
                tags.append(
                    f'<link rel="stylesheet" href="{url}">'
                    if css
                    else f'<script src="{url}"></script>'
                )
            else:
                tag = "style" if css else "script"
                tags.append(f"<{tag}>" + (ASSETS / path).read_text() + f"</{tag}>")
        icons = (ASSETS / "vendor/icons.json").read_text()
        notices = "\n".join(
            p.read_text() for p in sorted((ASSETS / "vendor").glob("*.LICENSE"))
        )
        font = asset("vendor/inter.woff2", "font/woff2")
        globe_scripts = f",globeScripts={_json(deferred)}" if notebook_shell else ""
        return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Constellation Insights · {self.model.get("title", "Constellation view")}</title>
<style>@font-face{{font-family:Inter;src:url('{font}');font-weight:100 900}}
body{{margin:0;background:#06070a;color:#fff}}</style>
</head><body>{notebook_shell}<main id="atlas"></main>
<script>const pages={_json(pages)}, initial={_json(kind if pages else model)},
textures={_json(textures)}, icons={icons}{globe_scripts};{geography}</script>
{"".join(tags)}
<!-- Third-party notices
{notices}
-->
</body></html>"""

    def _repr_html_(self) -> str:
        # mo.iframe supplies a virtual file URL for large outputs. Studio lacks
        # marimo's global __resizeIframe hook, so size this frame explicitly.
        frame = mo.iframe(self.document(), height=self.height).text
        return frame.replace(
            "onload='__resizeIframe(this)'",
            f"style='display:block;height:{self.height};border:0'",
        )


def _page(atlas: Atlas, slug: str) -> dict:
    page = {
        "kind": slug,
        "snapshot": atlas.snapshot,
        "publication": atlas.publication,
        "studies": {k: asdict(study) for k, study in PAGES.items()},
    }
    if slug != "overview":
        page["products"] = _product_models(atlas, slug)
    if atlas.period:
        page["period"] = atlas.period
    if slug in {"overview", "fire", "earthquake"}:
        reports = atlas.volcano_reports()
        if reports is not None:
            page["summits"] = reports.attrs["volcanoes"]
    return page


@dataclass(frozen=True)
class Layer:
    """A named data slice and its rendering policy. Station labels identify sites."""

    key: str
    data: xr.Dataset
    style: Study
    visible: bool = True

    def model(self, start: int, end: int) -> dict:
        ds = self.data
        if self.style.mode != "series" and not {"lat", "lon"} <= set(ds.coords):
            raise ValueError(f"{self.key} requires Earth coordinates or mode='series'")
        return {
            **asdict(self.style),
            "key": self.key,
            "visible": self.visible,
            "source": ds.attrs,
            "rows": rows_between(ds, start, end),
        }


def product_layer(atlas: Atlas, key: str) -> Layer:
    """Use an existing published product in a composite replay."""
    ds = atlas.product_observations(key)
    product = ds.attrs["product"]
    style = PAGES[product["pages"][0]]
    if product["kind"] == "series":
        style = replace(style, mode="series")
        # Only show a summary after the corresponding interval has closed.
        hours = product["parameters"].get("hours")
        if hours:
            ds = ds.assign_coords(time=ds.time + np.timedelta64(hours, "h"))
            ds.attrs["binHours"] = hours
        ds = ds.isel(obs=np.isfinite(ds.value))
    else:
        style = STUDIES["lightning"]
    title = f"{product['name']} · v{product['version']}"
    return Layer(product["key"], ds, replace(style, title=title))


def replay(
    atlas: Atlas,
    layers: Iterable[str | Layer] = tuple(STUDIES),
    *,
    view: Literal["globe", "tiles"] = "globe",
    window_hours: int = 6,
    satellites: bool | Iterable[str] = False,
    constellations: Iterable[str] | None = None,
    center: Center = (22, -92),
) -> Figure:
    """Compose registered feeds or custom xarray slices on one UTC clock.

    `satellites` is true for every track, or the NORAD IDs to draw.
    """
    if view not in ("globe", "tiles") or window_hours not in (1, 3, 6, 12, 24):
        raise ValueError("Use globe or tiles with a 1, 3, 6, 12 or 24 hour window")
    layers = list(layers)
    atlas.prefetch(
        [
            "orbits",
            *(f"observations/{item}" for item in layers if isinstance(item, str)),
        ]
    )
    tracks = atlas.read("orbits")
    if atlas.period:
        start, end = atlas.period["start"], atlas.period["end"]
    else:
        times = tracks.time.values.astype("datetime64[ms]").astype("int64")
        start, end = int(times[0]), int(times[-1])
    rendered = []
    keys = set()
    for item in layers:
        layer = (
            Layer(item, atlas.study(item), STUDIES[item])
            if isinstance(item, str)
            else item
        )
        if not layer.key or layer.key in keys:
            raise ValueError("Layer keys must be unique and nonempty")
        keys.add(layer.key)
        rendered.append(layer.model(start, end - 1 if atlas.period else end))
    if not rendered and not satellites:
        raise ValueError("Select at least one observation layer")
    return Figure(
        {
            "kind": "replay",
            "snapshot": atlas.snapshot,
            **_location(center),
            "view": view,
            "replay": {
                "start": start,
                "end": end,
                "hours": window_hours,
                "layers": rendered,
            },
            "orbits": _tracks(
                tracks,
                constellations,
                None if isinstance(satellites, bool) else satellites,
            )
            if satellites or constellations is not None
            else None,
        },
        "740px",
    )


def overview(atlas: Atlas | None = None, *, satellites=None, layers=None) -> Figure:
    """Compose the globe. The application's satellites and products replace the
    published constellations and the weekly layers.
    """
    atlas = atlas or Atlas()
    from .domain import (
        ProductLayer,
        attach_operations,
        fleet,
        ground_groups,
        overview_layers,
    )
    from .health import collection

    atlas.prefetch(
        ["stations", "orbits", *(f"observations/{slug}" for slug in STUDIES)]
    )
    ground = ground_groups(atlas)
    selected = (
        overview_layers(atlas)
        if layers is None
        else [ProductLayer(atlas, item) for item in layers]
    )
    composite = replay(
        atlas, selected, satellites=tuple(satellites or ()) or True
    ).model
    tracked = composite["orbits"]["satellites"]
    if satellites:
        tracked, untracked = fleet(satellites, tracked)
        composite["orbits"]["satellites"] = tracked
        composite |= {"untracked": untracked, "bodies": list(satellites)}
        attach_operations(atlas, untracked)
    attach_operations(atlas, tracked)
    counts = atlas.daily_counts()
    return Figure(
        {
            **composite,
            **_page(atlas, "overview"),
            "ground": ground,
            # The application has its own State of Health pages.
            **({} if satellites else {"soh": collection(atlas)}),
            "coverage": {
                "days": counts.day.values.astype("datetime64[D]").astype(str).tolist(),
                "counts": {
                    key: [
                        int(x) if np.isfinite(x) else None for x in counts[key].values
                    ]
                    for key in counts.data_vars
                },
            },
        },
        atlas=atlas,
    )


def soh(atlas: Atlas | None = None, body_id: str | None = None, *, data=None) -> Figure:
    """A body's recorded state of health and instrument calibration history."""
    from .health import collection, select

    atlas = atlas or Atlas()
    body_id, selected = select(
        data if data is not None else collection(atlas, body_id), body_id
    )
    body = next(body for body in selected["bodies"] if body["id"] == body_id)
    return Figure(
        {
            **_page(atlas, "soh"),
            "title": f"{body['name']} · State of Health",
            "bodyId": body_id,
            "soh": selected,
        },
        atlas=atlas,
    )


def subset_switch(label: str, mask: xr.DataArray):
    """Build a reactive marimo filter and show its sample size in the editor."""
    count = int(mask.sum())
    return mo.ui.checkbox(label=f"{label} ({count:,})", disabled=count == 0)


def _storm_model(
    ds: xr.Dataset, storm: str | None, tail_minutes: int, speed: int
) -> dict:
    if tail_minutes not in (1, 5, 15, 60) or speed not in (1, 5, 15, 30, 60, 120, 240):
        raise ValueError("Invalid flash tail or playback speed")
    source = dict(ds.attrs)
    catalog = source.pop("storms")
    ids = ds.storm.values
    choices = [
        {
            **item,
            "rows": _rows(ds.isel(obs=ids == item["id"]).sortby("time")),
        }
        for item in catalog
        if np.any(ids == item["id"])
    ]
    if not choices or (storm is not None and storm not in {s["id"] for s in choices}):
        raise ValueError("Choose a storm present in this dataset")
    return {
        "choices": choices,
        "source": source,
        "initial": storm if storm is not None else choices[0]["id"],
        "tail": tail_minutes,
        "speed": speed,
    }


def _product_models(atlas: Atlas, slug: str) -> list[dict]:
    """Project only published products assigned to this page, using the full source snapshot."""
    result = []
    for entry in atlas.products(slug):
        ds = atlas.read(entry["group"])
        if entry["kind"] == "storms":
            spec = _storm_model(ds, None, 5, 60) if ds.sizes["obs"] else None
            result.append({**entry, "storms": spec})
        else:
            times = ds.time.values.astype("datetime64[ms]").astype("int64")
            rows = [
                {
                    "time": int(time),
                    "value": float(value) if count else None,
                    "count": int(count),
                }
                for time, value, count in zip(
                    times, ds.value.values, ds["count"].values, strict=True
                )
            ]
            result.append(
                {
                    **entry,
                    "source": ds.attrs["source"],
                    "unit": ds.attrs["unit"],
                    "variable": ds.attrs["variable"],
                    "rows": rows,
                }
            )
    return result


def storm_replay(
    atlas: Atlas,
    storm: str | None = None,
    *,
    tail_minutes: int = 5,
    speed: int = 60,
    data: xr.Dataset | None = None,
) -> Figure:
    """Replay continuous GLM observations in an independent tiled map."""
    ds = atlas.storms() if data is None else data
    if ds is None:
        raise ValueError("This snapshot has no continuous lightning observations")
    return Figure(
        {
            **asdict(STUDIES["lightning"]),
            "kind": "storm",
            "snapshot": atlas.snapshot,
            "storms": _storm_model(ds, storm, tail_minutes, speed),
        },
        "740px",
    )


def dashboard(
    atlas: Atlas, slug: str, ds: xr.Dataset, *, prefer_weekly: bool = False
) -> Figure:
    """Compose a linked surface or solar view with study plots and records."""
    from constellation_insights.science.findings import compare

    rows = _rows(atlas.link_orbits(ds)) if ds.sizes["obs"] else []
    model = {
        **_page(atlas, slug),
        **asdict(STUDIES[slug]),
        "source": ds.attrs,
        "rows": rows,
    }
    if finding := compare(slug, rows):
        model["finding"] = finding
    if slug == "space_weather":
        from constellation_insights.science.solar import (
            disk_model,
            kp_model,
            wind_model,
        )

        model["solarWind"] = wind_model(
            atlas.solar_wind(), atlas.publication["end"], atlas.period
        )
        if (data := atlas.solar()) is not None:
            model["solarEvents"] = disk_model(data)
            if "kp" in data:
                model["kp"] = kp_model(data)
    if slug in STORY_TITLES and rows:
        model["story"] = weekly_story(slug, rows)
    if slug == "lightning" and (flashes := atlas.storms()) is not None:
        model["storms"] = _storm_model(flashes, None, 5, 60)
        model["preferWeekly"] = prefer_weekly
    return Figure(model, atlas=atlas)


def solar_disk(
    atlas: Atlas,
    *,
    autoplay: bool = False,
    hours_per_second: float = 2,
    tail_hours: int = 6,
) -> Figure:
    """Open Space Weather Observations with the requested flare replay settings."""
    if hours_per_second not in (0.5, 1, 2, 4, 8) or tail_hours not in (1, 3, 6, 12, 24):
        raise ValueError("Invalid solar playback speed or flare tail")
    playback = {
        "autoplay": autoplay,
        "hoursPerSecond": hours_per_second,
        "tailHours": tail_hours,
    }
    page = dashboard(atlas, "space_weather", atlas.study("space_weather"))
    if "solarEvents" not in page.model:
        raise ValueError("This snapshot has no solar event catalog")
    return Figure(
        {**page.model, "defaultView": "observations", "solarPlayback": playback},
        atlas=atlas,
    )


def story(dashboard: Figure) -> Figure:
    """Open a dashboard's narrative projection, sharing its rows and snapshot."""
    if "story" not in dashboard.model:
        raise ValueError("Choose a single-feed dashboard for a weekly story")
    return Figure(
        {**dashboard.model, "defaultView": "story"}, dashboard.height, dashboard.atlas
    )


def story_selection(
    study: str, ds: xr.Dataset, token: str
) -> tuple[str, xr.Dataset] | None:
    """Reconstruct a chart selection against the pinned dataset in time order."""
    if study not in STORY_TITLES or not token:
        return None
    for i, chapter in enumerate(weekly_story(study, _rows(ds))["chapters"], 1):
        for j, bar in enumerate(chapter["bins"], 1):
            if token == f"{i}.{j}" and bar["indices"]:
                label = f"{chapter['metric']} · {bar['label']}"
                return label, ds.isel(obs=sorted(bar["indices"]))
    return None


def _location(center: Center) -> dict:
    if isinstance(center, str):
        place = places.search(center)
        if place is None:
            raise ValueError(f"No matching city or coordinates for {center!r}")
        center = place
    if isinstance(center, places.Place):
        return {
            "center": [center.lat, center.lon],
            "place": {**asdict(center), "label": center.label},
        }
    return {"center": center}


def earth(
    tracks: xr.Dataset | None = None,
    *,
    constellations: Iterable[str] | None = None,
    points: xr.Dataset | None = None,
    center: Center = (22, -92),
    color="#62dfff",
) -> Figure:
    """Show points and orbits centered on (lat, lon), a city name or a Place."""
    model = {"kind": "earth", **_location(center), "color": color}
    if tracks is not None:
        model["orbits"] = _tracks(tracks, constellations)
    elif constellations is not None:
        raise ValueError("Provide orbit tracks when choosing constellations")
    if points is not None:
        model.update(_point_layer(points))
    return Figure(model, "560px")


def sun() -> Figure:
    return Figure({"kind": "sun", "body": "sun"}, "560px")


def sun_earth() -> Figure:
    """Orbit a schematic Sun–Earth pair with Earth lit at the current UTC time."""
    return Figure({"kind": "sun_earth", "body": "sun"}, "560px")


def _point_layer(ds: xr.Dataset) -> dict:
    if not {"lat", "lon"} <= set(ds.coords):
        raise ValueError("An Earth layer requires geolocated observations")
    return {"source": ds.attrs, "rows": _rows(ds)}


def tiles(ds: xr.Dataset, *, center: Center = (10, 0), color="#62dfff") -> Figure:
    """Map observations centered on (lat, lon), a city name or a Place."""
    return Figure(
        {
            "kind": "tiles",
            **_location(center),
            "color": color,
            **_point_layer(ds),
        },
        "520px",
    )


def chart(
    ds: xr.Dataset,
    kind: Literal["timeseries", "histogram"] = "timeseries",
    *,
    color="#62dfff",
) -> Figure:
    if kind not in {"timeseries", "histogram"}:
        raise ValueError(f"Unknown chart kind: {kind}")
    return Figure(
        {"kind": kind, "color": color, "source": ds.attrs, "rows": _rows(ds)}, "300px"
    )


def volcanology(
    atlas: Atlas,
    volcano: str | None = None,
    *,
    radius_km: int = 25,
    window_hours: int = 24,
) -> Figure:
    """Compose regional VIIRS, seismicity and USGS notices on the atlas clock."""
    from constellation_insights.science.findings import regional

    from .volcanology import nearby, report_coverage, report_rows

    if radius_km not in (5, 10, 25, 50) or window_hours not in (6, 12, 24, 48, 168):
        raise ValueError("Invalid volcano radius or trailing window")
    model = {**_page(atlas, "volcanology"), **asdict(PAGES["volcanology"])}
    notices = atlas.volcano_reports()
    if notices is None:
        return Figure({**model, "volcanology": None}, atlas=atlas)
    sites = notices.attrs["volcanoes"]
    ids = [site["id"] for site in sites]
    if volcano is not None and volcano not in ids:
        raise ValueError("Unknown volcano")
    if atlas.period:
        start, end = atlas.period["start"], atlas.period["end"]
        window_hours = (end - start) / 3_600_000
    else:
        times = (
            atlas.read("orbits").time.values.astype("datetime64[ms]").astype("int64")
        )
        start, end = int(times[0]), int(times[-1])
    reports = report_rows(notices, start, end)
    feeds = {k: atlas.volcano_observations(k) for k in ("fire", "earthquake")}
    choices = []
    for site in sites:
        choice = {**site, "reports": [r for r in reports if r["volcano"] == site["id"]]}
        for key, ds in feeds.items():
            local = nearby(ds, site, 50)
            choice[key] = Layer(key, local, STUDIES[key]).model(start, end)["rows"]
        choices.append(choice)
    model["finding"] = regional(choices)
    model["volcanology"] = {
        "choices": choices,
        "initial": volcano or ("kilauea" if "kilauea" in ids else ids[0]),
        "start": start,
        "end": end,
        "radius": radius_km,
        "hours": window_hours,
        "fullCoverage": report_coverage(notices, start, end),
        "sources": [
            *(ds.attrs for ds in feeds.values()),
            {
                "agency": "USGS Volcano Hazards Program",
                "description": notices.attrs["description"],
                "source_url": notices.attrs["source_url"],
            },
        ],
    }
    return Figure(model, atlas=atlas)
