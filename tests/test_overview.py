"""Overview draws the products and satellites that the application declares."""

import json
import runpy
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from constellation_insights.config.application import load_app
from constellation_insights.geography.outlines import hull
from constellation_insights.publishing import products
from constellation_insights.server import atlas as host
from constellation_insights.server.controls import control_panel
from constellation_insights.storage.history import RangeAtlas, publications
from constellation_insights.storage.store import Atlas
from constellation_insights.ui import plots

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "constellation-insights.toml"
CUSTOM = {"from": "2026-12-11T10:01Z", "to": "2026-12-11T16:02Z"}


@pytest.fixture(scope="module")
def app():
    return load_app(CONFIG)


def document(app, **params):
    _, interval = control_panel(app, app.state(params))
    return host.render_atlas(app, "<nav>menu</nav>", interval)


def overview(app, **params):
    html = document(app, **params)
    return json.JSONDecoder().raw_decode(html.partition(" initial=")[2])[0]


def by_key(model):
    return {layer["key"]: layer for layer in model["replay"]["layers"]}


@pytest.mark.parametrize(
    "params,flashes,cells,fires",
    [
        ({"window": "24h"}, 875, 12, 639),
        ({"window": "6h"}, 248, None, 72),
        (CUSTOM, 187, None, 159),
    ],
)
def test_each_window_counts_its_own_records(app, params, flashes, cells, fires):
    layers = by_key(overview(app, **params))
    assert list(layers) == [item.product.id for item in app.layers]
    assert len(layers["lightning.flashes"]["rows"]) == flashes
    assert len(layers["fire.detections"]["rows"]) == fires
    storms = layers["lightning.storm_cells"]
    assert storms["available"] is (cells is not None)
    assert len(storms["rows"]) == (cells or 0)
    # One layer without coverage leaves the others usable.
    assert layers["lightning.flashes"]["available"]
    assert layers["weather.temperatures"]["available"]


def test_storm_cells_keep_their_identity_when_the_range_cuts_through_them(app):
    hour = 3_600_000
    whole = by_key(overview(app, window="24h"))["lightning.storm_cells"]
    part = by_key(
        overview(app, **{"from": "2026-12-15T07:20Z", "to": "2026-12-15T07:30Z"})
    )["lightning.storm_cells"]
    ((start, end),) = whole["coverage"]
    assert end - start == hour
    assert part["coverage"] == [[start + hour // 3, start + hour // 2]]
    assert part["rows"] and all(row in whole["rows"] for row in part["rows"])
    assert whole["geometry"] == "outlines"
    assert whole["source"]["run"] == "storm_detection@1.0.0"
    assert sum(row["value"] for row in whole["rows"]) == 2917
    for row in whole["rows"]:
        assert start <= row["time"] < row["end"] <= end
        assert len(row["outline"]) >= 3


def test_a_complete_catalog_tells_zero_from_missing(app):
    layers = by_key(
        overview(app, **{"from": "2026-12-15T07:20Z", "to": "2026-12-15T07:30Z"})
    )
    quakes, fires = layers["earthquake.epicenters"], layers["fire.detections"]
    assert quakes["rows"] == fires["rows"] == []
    assert quakes["available"] and quakes["coverage"]
    assert not fires["available"] and fires["coverage"] is None


def test_the_layer_list_changes_only_the_layers(app):
    notices = plots.PAGES["volcanology"]
    quakes = app.layers[-1]
    product = replace(
        quakes.product,
        id="volcanology.notices",
        phenomenology="volcanology",
        source="volcanology/reports",
        color=notices.color,
    )
    chosen = (
        replace(quakes, product=product, visible=False),
        replace(app.layers[0], visible=False),
    )
    before = overview(app, window="24h")
    after = overview(replace(app, layers=chosen), window="24h")
    layers = by_key(after)
    assert list(layers) == ["volcanology.notices", "lightning.flashes"]
    assert layers["volcanology.notices"]["source"]["unit"] == "notice"
    assert layers["volcanology.notices"]["rows"]
    assert not layers["lightning.flashes"]["visible"]
    for model in (before, after):
        del model["replay"]["layers"]
    assert before == after
    empty = overview(replace(app, layers=()), window="24h")
    assert empty["replay"]["layers"] == []
    assert len(empty["bodies"]) == 10


def test_bodies_come_from_the_application_and_tracks_join_by_id(app):
    model = overview(app, window="24h")
    tracked = {sat["id"]: sat for sat in model["orbits"]["satellites"]}
    assert model["bodies"] == list(app.satellites)
    assert len(model["bodies"]) == 10 and len(tracked) == 9
    (npp,) = model["untracked"]
    assert (npp["id"], npp["name"], npp["group"]) == ("37849", "Suomi NPP", "JPSS")
    assert "positions" not in npp
    assert "VIIRS" in npp["instruments"]
    assert "VIIRS" in {s["code"] for s in npp["mission"]["instruments"]}
    assert all(sat["positions"] for sat in tracked.values())

    # A new name in the declaration reaches every place that shows the satellite.
    members = tuple(
        replace(member, name="Renamed", group_name="Other")
        if member.id == "60133"
        else member
        for member in app.satellites.members
    )
    renamed = replace(app, satellites=replace(app.satellites, members=members))
    sats = {s["id"]: s for s in overview(renamed, window="24h")["orbits"]["satellites"]}
    assert (sats["60133"]["name"], sats["60133"]["group"]) == ("Renamed", "Other")
    assert sats["60133"]["positions"] == tracked["60133"]["positions"]


def test_rendering_reads_results_and_never_runs_a_model(app, monkeypatch):
    # Publishing the bundled sample derives its products, as the pipeline does.
    host._sample()
    host._document.cache_clear()

    def refuse(*args, **kwargs):
        raise AssertionError("Overview ran a model")

    # Detector scripts are files, never modules, so loading one goes through runpy.
    monkeypatch.setattr(products, "_compute", refuse)
    monkeypatch.setattr(runpy, "run_path", refuse)
    assert by_key(overview(app, window="24h"))["lightning.storm_cells"]["rows"]
    assert by_key(overview(app, **CUSTOM))["lightning.flashes"]["rows"]


def test_a_publication_without_the_result_leaves_the_layer_unavailable(
    app, monkeypatch
):
    def missing(self, name, **kwargs):
        raise KeyError(name)

    monkeypatch.setattr(Atlas, "derived", missing)
    model = plots.overview(host._sample(), layers=app.layers).model
    storms = by_key(model)["lightning.storm_cells"]
    assert not storms["available"] and storms["coverage"] == []
    assert storms["source"]["description"]
    assert by_key(model)["lightning.flashes"]["rows"]


def test_documents_are_cached_by_what_they_show(app):
    host._document.cache_clear()
    first = document(app, window="24h")
    again = load_app(CONFIG)
    assert again is not app
    assert document(again, window="24h") == first
    assert host._document.cache_info().misses == 1
    document(replace(app, layers=app.layers[:1]), window="24h")
    assert host._document.cache_info().misses == 2
    assert host._document.cache_info().maxsize == 5
    assert "<nav>menu</nav>" in first


def test_only_the_application_defers_the_globe_engines(app):
    html = document(app, window="24h")
    scripts, _ = json.JSONDecoder().raw_decode(html.partition("globeScripts=")[2])
    engines = [url.split("?v=")[0] for url in scripts]
    assert engines == [
        "/assets/vendor/cesium.js",
        "/assets/vendor/cesium-assets.js",
        "/assets/vendor/three.js",
    ]
    assert not any(f'<script src="{engine}' in html for engine in engines)
    weekly = plots.overview(host._sample()).document(assets_url="/assets")
    assert "globeScripts=" not in weekly
    places = [weekly.index(f'<script src="{engine}') for engine in engines]
    assert places == sorted(places) and places[-1] < weekly.index("/assets/app.js")


def test_the_weekly_overview_keeps_its_own_layers_and_constellations():
    sample = host._sample()
    model = plots.overview(sample).model
    expected = [k for k, s in plots.PAGES.items() if s.overview != "skip"]
    assert list(by_key(model)) == expected
    assert not {"geometry", "available", "study"} & by_key(model)["fire"].keys()
    assert not {"untracked", "bodies"} & model.keys()
    assert model["soh"]["bodies"]
    groups = plots.constellations_in(sample.read("orbits"))
    assert {sat["id"] for sat in model["orbits"]["satellites"]} == {
        id for members in groups.values() for id in members
    }


def test_a_layer_only_change_needs_no_other_file(tmp_path):
    """The same project with a different [app.atlas] table offers other products."""
    for name in ("constellations", "phenomenologies", "notebooks"):
        shutil.copytree(ROOT / name, tmp_path / name)
    for recipe in ROOT.glob("algorithms/*/algorithm.toml"):
        copy = tmp_path / recipe.relative_to(ROOT)
        copy.parent.mkdir(parents=True)
        shutil.copy(recipe, copy)
    text = CONFIG.read_text()
    head, _, rest = text.partition("layers = [")
    layers = 'layers = [{ product = "volcanology.notices", visible = true }]'
    config = tmp_path / "app.toml"
    config.write_text(head + layers + rest.partition("\n]")[2])
    changed, original = load_app(config), load_app(CONFIG)
    assert list(by_key(overview(changed, window="24h"))) == ["volcanology.notices"]
    assert [p.id for p in changed.pages] == [p.id for p in original.pages]
    assert list(changed.satellites) == list(original.satellites)


def test_a_range_before_any_storm_window_is_not_zero_storms(app):
    """Daily ranges without the study hour say nothing about storms there."""
    sample = host._sample()
    _, interval = control_panel(app, app.state(CUSTOM))
    selected = RangeAtlas(sample.repo, publications(sample, pinned=True), *interval)
    storms = by_key(plots.overview(selected, layers=app.layers).model)[
        "lightning.storm_cells"
    ]
    assert (storms["available"], storms["coverage"], storms["rows"]) == (False, [], [])


def test_hull_is_convex_and_continues_across_the_antimeridian():
    square = hull([0, 0, 2, 2, 1, 0], [0, 2, 2, 0, 1, 1])
    assert square == [(0, 0), (0, 2), (2, 2), (2, 0)]
    crossing = hull([0, 1, 0, -1], [179, -179, -178, 180])
    lon = [x for _, x in crossing]
    assert len(crossing) == 4 and max(lon) - min(lon) == 3
    assert hull([], []) == []
    assert hull([1, 1], [2, 2]) == [(1, 2)]
