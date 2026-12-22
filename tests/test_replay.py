"""Replay data contracts and the layer workshop's marimo graph."""

import runpy
from types import SimpleNamespace

import icechunk as ic
import numpy as np
import pytest
import xarray as xr

from constellation_insights.config.catalog import ROOT, STUDIES
from constellation_insights.storage.store import Atlas, ingest
from constellation_insights.ui import plots


@pytest.fixture(scope="module")
def atlas():
    repo = ic.Repository.create(ic.in_memory_storage())
    return Atlas(repo, snapshot=ingest(repo))


def test_layer_clips_inclusively_and_preserves_tie_order():
    data = xr.Dataset(
        {"value": ("obs", [3, 4, 5, 6, 7, 8]), "label": ("obs", list("abcdef"))},
        coords={"time": ("obs", np.array([2, 0, 1, 3, 1, -1], dtype="datetime64[ms]"))},
    )
    layer = plots.Layer("flux", data, STUDIES["space_weather"], visible=False)
    model = layer.model(0, 2)
    assert not model["visible"]
    assert [row["label"] for row in model["rows"]] == list("bcea")
    assert layer.model(4, 5)["rows"] == []
    with pytest.raises(ValueError, match="coordinates"):
        plots.Layer("bad", data, STUDIES["fire"]).model(0, 2)


def test_replay_combines_registered_and_custom_layers_on_the_orbit_clock(atlas):
    data = atlas.study("weather").isel(obs=slice(0, 2))
    layer = plots.Layer("air", data, STUDIES["weather"])
    model = plots.replay(atlas, ["fire", layer], window_hours=12).model
    replay = model["replay"]
    assert model["orbits"] is None
    assert replay["hours"] == 12
    assert [item["key"] for item in replay["layers"]] == ["fire", "air"]
    clock = atlas.read("orbits").time.values.astype("datetime64[ms]").astype(int)
    assert (replay["start"], replay["end"]) == (clock[0], clock[-1])
    assert replay["end"] - replay["start"] == 7 * 24 * 3600 * 1000
    for item, source in zip(replay["layers"], [atlas.study("fire"), data], strict=True):
        times = source.time.values.astype("datetime64[ms]").astype(int)
        expected = times[(clock[0] <= times) & (times <= clock[-1])]
        assert [row["time"] for row in item["rows"]] == expected.tolist()


@pytest.mark.parametrize(
    "options",
    [
        {"layers": []},
        {"layers": ["fire", "fire"]},
        {"view": "sun"},
        {"window_hours": 2},
    ],
)
def test_replay_rejects_invalid_configuration(atlas, options):
    with pytest.raises(ValueError):
        plots.replay(atlas, **options)


def test_overview_separates_fixed_sites_from_replay_observations(atlas):
    model = plots.overview(atlas).model
    layers = {item["key"]: item for item in model["replay"]["layers"]}
    assert set(layers) == set(STUDIES)
    assert model["orbits"]["satellites"]
    assert layers["space_weather"]["mode"] == "series"
    sites = {group["study"]: group["records"] for group in model["ground"]}
    labels = [row["label"] for row in sites["weather"]]
    assert len(labels) == len(set(labels))
    assert set(labels) == set(atlas.study("weather").label.values)
    assert len(sites["earthquake"]) == atlas.read("stations").sizes["station"]
    assert all("time" not in site for group in sites.values() for site in group)


def test_workshop_composes_selected_layers_and_view(atlas):
    app = runpy.run_path(str(ROOT / "notebooks/layers.py"))["app"]
    selected = ["lightning", "space_weather"]
    _, defs = app.run(
        defs={
            "atlas": atlas,
            "choices": SimpleNamespace(value=selected),
            "layout": SimpleNamespace(value="tiles"),
            "satellites": SimpleNamespace(value=True),
        }
    )
    model = defs["composite"].model
    assert model["snapshot"] == atlas.snapshot
    assert model["view"] == "tiles"
    assert model["orbits"]["satellites"]
    assert [item["key"] for item in model["replay"]["layers"]] == selected


def test_storm_viewer_shares_cases_without_changing_weekly_counts(atlas):
    weekly = atlas.study("lightning")
    dashboard = plots.dashboard(atlas, "lightning", weekly).model
    assert len(dashboard["rows"]) == weekly.sizes["obs"]
    storms = atlas.storms()
    assert storms is not None
    viewer = plots.storm_replay(atlas, tail_minutes=15, speed=5)
    cases = viewer.model["storms"]
    assert cases["choices"] == dashboard["storms"]["choices"]
    assert cases["tail"] == 15 and cases["speed"] == 5
    assert sum(len(c["rows"]) for c in cases["choices"]) == storms.sizes["obs"]
    assert "storms.js" in viewer.document(assets_url="/assets")
    for case in cases["choices"]:
        times = [row["time"] for row in case["rows"]]
        expected = storms.time[storms.storm == case["id"]]
        assert times == expected.values.astype("datetime64[ms]").astype(int).tolist()


def test_storm_viewer_respects_an_independent_notebook_subset(atlas):
    storms = atlas.storms()
    key = storms.attrs["storms"][-1]["id"]
    region = storms.isel(obs=storms.storm == key)
    viewer = plots.storm_replay(atlas, data=region.isel(obs=slice(0, 2)))
    spec = viewer.model["storms"]
    assert spec["initial"] == key
    assert len(spec["choices"]) == 1
    assert len(spec["choices"][0]["rows"]) == 2
    with pytest.raises(ValueError, match="storm"):
        plots.storm_replay(atlas, storm="absent")
    with pytest.raises(ValueError, match="tail"):
        plots.storm_replay(atlas, tail_minutes=8)
