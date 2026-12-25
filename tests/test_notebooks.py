"""Smoke checks for the figures that notebooks and the HTML export share."""

import base64
import hashlib
import json
import re

import icechunk as ic
import numpy as np
import pytest

from constellation_data import cli, plots
from constellation_data.storage.store import Atlas
from constellation_insights.config.catalog import PAGES, STUDIES
from constellation_insights.geography import places


def test_the_exported_globe_holds_every_study_of_one_snapshot(tmp_path, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORE", str(tmp_path / "atlas"))
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_SNAPSHOT", raising=False)
    atlas = Atlas()
    figures = {"overview": plots.overview(atlas)}
    for slug in STUDIES:
        figures[slug] = plots.dashboard(atlas, slug, atlas.study(slug))
    home = figures["overview"].model
    for slug, figure in figures.items():
        assert figure.model["snapshot"] == home["snapshot"]
        assert figure.model["kind"] == slug
        if slug in STUDIES:
            total = sum(v or 0 for v in home["coverage"]["counts"][slug])
            assert len(figure.model["rows"]) == total
            assert len(figure.model["story"]["chapters"]) == 3
    assert {s["name"] for s in home["orbits"]["satellites"]} >= {"GOES-18", "GOES-19"}
    assert any(s["mission"]["summary"] for s in home["orbits"]["satellites"])
    output = tmp_path / "globe.html"
    command = ["constellation-insights", "export", "--output", str(output)]
    monkeypatch.setattr("sys.argv", command)
    cli.main()
    html = output.read_text()
    assert "data:image/webp;base64," in html
    assert not re.search(r'<script src=|<link rel="stylesheet"', html)
    assert all(json.dumps(study.title) in html for study in PAGES.values())


def test_studio_story_and_dashboard_share_the_selection(atlas):
    ds = atlas.study("earthquake")
    selection = ds.isel(obs=ds.value >= 5)
    dashboard = plots.dashboard(atlas, "earthquake", selection)
    story = plots.story(dashboard)
    assert "defaultView" not in dashboard.model
    assert story.model["defaultView"] == "story"
    assert story.model["rows"] is dashboard.model["rows"]
    assert story.model["story"] is dashboard.model["story"]
    assert story.atlas is atlas
    assert all("depth_km" in r and r["url"] for r in story.model["rows"])
    daily = story.model["story"]["chapters"][0]["bins"]
    assert sum(b["value"] for b in daily) == selection.sizes["obs"]
    assert "story.js" in story.document(assets_url="/assets")
    with pytest.raises(ValueError, match="single-feed"):
        plots.story(plots.earth())


@pytest.fixture
def atlas(monkeypatch):
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_SNAPSHOT", raising=False)
    return Atlas(ic.Repository.create(ic.in_memory_storage()))


def test_instrument_links_do_not_extrapolate_or_misidentify_platforms(atlas):
    ds = atlas.study("lightning").isel(obs=slice(0, 3)).load()
    times = ds.time.values.copy()
    times[0] = np.datetime64("1970-01-01")
    ds = ds.assign_coords(
        time=("obs", times), platform=("obs", ["GOES-19", "unknown", "GOES-19"])
    )
    assert atlas.link_orbits(ds).replayable.values.tolist() == [False, False, True]
    assert "replayable" not in atlas.link_orbits(atlas.study("weather"))


def test_standalone_figures_use_only_the_required_assets(atlas):
    points = atlas.study("weather")
    for figure in [
        plots.earth(),
        plots.earth(atlas.read("orbits")),
        plots.tiles(points),
    ]:
        html = figure.document(assets_url="/assets")
        assert "day.webp" in html
        assert re.search(
            r'const placeCatalog="/assets/places\.json\?v=[a-f0-9]{12}"', html
        )
        assert (
            html.index("places.js") < html.index("geography.js") < html.index("app.js")
        )
        assert "sun.webp" not in html
        assert "moon.jpg" not in html
        assert (
            html.index("vendor/cesium.js")
            < html.index("vendor/cesium-assets.js")
            < html.index("terrain.js")
            < html.index("cesium-globe.js")
            < html.index("space.js")
            < html.index("app.js")
        )
    solar = plots.sun().document(assets_url="/assets")
    assert "placeCatalog" not in solar
    assert "cesium.js" not in solar
    assert "sun.webp" in solar and "leaflet.js" not in solar
    weather = plots.dashboard(atlas, "space_weather", atlas.study("space_weather"))
    html = weather.document(assets_url="/assets")
    assert "solar-disk.js" in html and "solar.js" not in html
    assert "cesium.js" not in html and "vendor/three.js" not in html
    assert [d["product"] for d in weather.model["kp"]["days"]] == ["3-day"] * 3 + [
        "27-day"
    ] * 4
    html = plots.sun_earth().document(assets_url="/assets")
    assert "cesium-globe.js" in html
    assert "day.webp" in html and "sun.webp" in html and "leaflet.js" not in html
    assert html.index("ephemeris.js") < html.index("solar.js") < html.index("app.js")
    assert plots.storm_replay(atlas).model["storms"]["speed"] == 60
    assert plots.storm_replay(atlas, speed=240).model["storms"]["speed"] == 240
    for kind in ["timeseries", "histogram"]:
        html = plots.chart(points, kind).document(assets_url="/assets")
        assert "placeCatalog" not in html
        assert ".webp" not in html
        assert "cesium.js" not in html
        assert "charts.js" in html


def test_shared_place_centers_preserve_observations_and_replay(atlas):
    point = places.search("Denver, CO")
    assert point is not None
    ds = atlas.study("weather").isel(obs=slice(0, 2))
    globe = plots.earth(points=ds, center="Denver, Colorado")
    tiles = plots.tiles(ds, center=point)
    replay = plots.replay(atlas, ["weather"], center=point)
    for figure in (globe, tiles, replay):
        assert figure.model["center"] == [point.lat, point.lon]
        assert figure.model["place"]["id"] == point.id
        assert figure.model["place"]["label"] == point.label
    assert tiles.model["rows"] == globe.model["rows"] == plots.tiles(ds).model["rows"]
    assert "place" not in plots.earth(center=(39, -104)).model
    with pytest.raises(ValueError, match="No matching city"):
        plots.earth(center="91, 0")


def test_export_embeds_one_offline_index_without_a_server(monkeypatch):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_MBTILES", "/private/test.mbtiles")
    html = plots.earth(center="Paris, TX").document()
    assert html.count("const placeCatalog=") == 1
    catalog, _ = json.JSONDecoder().raw_decode(html.split("const placeCatalog=")[1])
    assert catalog == json.loads((plots.ASSETS / "places.json").read_bytes())
    assert 'const regionalImagery={"url":null}' in html
    assert "/private/test.mbtiles" not in html
    assert "/assets/places.json" not in html


@pytest.mark.parametrize("assets_url", ["/assets", None])
@pytest.mark.parametrize("with_pages", [False, True])
def test_overview_and_embedded_pages_package_the_original_moon_jpeg(
    assets_url, with_pages
):
    pages = {"overview": {"kind": "overview"}} if with_pages else None
    figure = plots.Figure({"kind": "earth" if with_pages else "overview"})
    html = figure.document(assets_url=assets_url, pages=pages)
    textures, _ = json.JSONDecoder().raw_decode(html.split("\ntextures=", 1)[1])
    original = (plots.ASSETS / "textures/moon.jpg").read_bytes()
    assert hashlib.sha256(original).hexdigest() == (
        "380fa69424e1cd2268816e346dc56393bd1c809b8e0cb078e705ec469a5847db"
    )
    if assets_url:
        assert textures["moon"] == "/assets/textures/moon.jpg"
    else:
        prefix, payload = textures["moon"].split(",", 1)
        assert prefix == "data:image/jpeg;base64"
        assert base64.b64decode(payload) == original
