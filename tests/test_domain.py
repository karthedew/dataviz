"""Exercise discovery and replay with isolated Icechunk publications."""

import json
import runpy
import shutil
from dataclasses import replace

import icechunk as ic
import pytest

from constellation_insights.config.catalog import (
    PAGES,
    STUDIES,
    load_phenomenologies,
    routes,
)
from constellation_insights.config.registry import load_registry
from constellation_insights.storage import store
from constellation_insights.storage.store import SAMPLES, Atlas, ingest
from constellation_insights.ui import plots


@pytest.fixture
def repo(monkeypatch):
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_SNAPSHOT", raising=False)
    return ic.Repository.create(ic.in_memory_storage())


def test_observations_events_and_bodies_share_one_snapshot(repo):
    atlas = Atlas(repo)
    assert {g["source"] for g in load_registry().ground} == {
        "stations",
        "observations/weather",
    }
    catalog = {b["id"]: b for b in atlas.bodies()}
    assert catalog["60133"]["kind"] == "satellite"
    assert catalog["IU.ADK"]["kind"] == "ground"
    assert all(b["instruments"] and not b["health"] for b in catalog.values())
    assert set(atlas.study("weather").body.values) <= catalog.keys()
    assert {b["kind"] for b in atlas.bodies("volcanology")} == {"satellite", "ground"}
    assert {b["kind"] for b in atlas.bodies("weather")} == {"ground"}
    assert set(atlas.sources("lightning")) == {"observations/lightning", "storms"}
    storm = atlas.event("lightning", "Thunderstorms", "cochabamba")
    assert set(storm.storm.values) == {"cochabamba"}
    assert set(storm.body.values) == {"60133"}
    flares = atlas.sources("space_weather")["solar/flares"]
    key = str(flares.id.values[0])
    event = atlas.event("space_weather", "Solar flares", key)
    assert event.id.values.tolist() == [key]
    with pytest.raises(KeyError, match="Unknown event"):
        atlas.event("lightning", "Unknown", "a")


def test_overview_policy_is_independent_of_science_and_body_access(repo, monkeypatch):
    atlas = Atlas(repo)
    for slug, policy in (
        ("weather", "skip"),
        ("lightning", "off"),
        ("volcanology", "on"),
    ):
        monkeypatch.setitem(PAGES, slug, replace(PAGES[slug], overview=policy))
    model = plots.overview(atlas).model
    layers = {layer["key"]: layer for layer in model["replay"]["layers"]}
    assert "weather" not in layers
    assert not layers["lightning"]["visible"]
    notices = layers["volcanology"]
    assert notices["visible"] and notices["rows"]
    assert notices["source"]["unit"] == "notice"
    assert "weather" in {group["study"] for group in model["ground"]}
    assert "observations/weather" in atlas.sources("weather")


STUDY = """
title = "Local observations"
description = "Compare airport readings across two feeds."
category = "Atmosphere"
icon = "cloud"
color = "#abc123"
sources = ["observations/local", "observations/weather"]
"""


@pytest.mark.parametrize(
    "extra,match",
    [
        ('overview = "hidden"', "overview"),
        ('events = [{name = "a", group = "storms", tag = "storm"}]', "event group"),
        ('instrumemts = ["T"]', "unknown field"),
        ("center = [93, 0]", "center"),
    ],
)
def test_invalid_study_is_rejected_at_discovery(tmp_path, extra, match):
    (tmp_path / "local.toml").write_text(STUDY + extra)
    with pytest.raises(ValueError, match=match):
        load_phenomenologies(tmp_path)


def test_new_study_uses_the_shared_notebook_and_tagged_events(
    tmp_path, monkeypatch, repo
):
    (tmp_path / "local.toml").write_text(
        STUDY
        + 'events = [{name = "Sample", group = "observations/local", tag = "event"}]'
    )
    spec = load_phenomenologies(tmp_path)["local"]
    for catalog in (STUDIES, PAGES):
        monkeypatch.setitem(catalog, "local", spec)
    monkeypatch.setattr(store, "OBSERVATIONS", (*store.OBSERVATIONS, "local"))
    root = shutil.copytree(SAMPLES, tmp_path / "data")
    sample = json.loads((root / "samples" / "weather.json").read_text())
    sample["records"] = [
        dict(row, event=str(i % 2)) for i, row in enumerate(sample["records"][:8])
    ]
    (root / "samples" / "local.json").write_text(json.dumps(sample))
    atlas = Atlas(repo, ingest(repo, root))
    assert routes()["local"].name == "phenomenology.py"
    assert atlas.event("local", "Sample", "1").sizes["obs"] == 4
    app = runpy.run_path(str(routes()["local"]))["app"]
    _, cells = app.run(defs={"atlas": atlas, "study_key": "local"})
    assert set(cells["sources"]) == set(spec.sources)
    assert cells["observations"].sizes["obs"] == 8
    assert all(key in cells for key in ("observations_view", "briefing", "bulletin"))


def test_engineering_readbacks_are_pinned_and_validated(tmp_path, repo):
    source = shutil.copytree(SAMPLES, tmp_path / "data")
    path = source / "operations.json"
    example = {
        "body": "60133",
        "time": "2026-12-10T13:00:00Z",
        "metric": "test",
        "value": 12,
        "unit": "K",
    }
    records = [
        example,
        dict(example, time="2026-12-10T12:00:00Z", value=11),
        dict(example, instrument="GLM", register="test"),
        dict(example, body="IU.ADK", instrument="SEIS"),
    ]

    def publish(rows):
        path.write_text(
            json.dumps({"source_url": "https://example.org/", "records": rows})
        )
        return ingest(repo, source)

    atlas = Atlas(repo, publish(records))
    assert atlas.health("60133").value.values.tolist() == [11, 12]
    assert atlas.calibration("60133", "GLM").register.item() == "test"
    assert atlas.calibration("IU.ADK", "SEIS").value.item() == 12
    bodies = {b["id"]: b for b in atlas.bodies()}
    (health,) = bodies["60133"]["health"]
    assert health["value"] == 12 and health["time"] == example["time"]
    sensors = {s["code"]: s for s in bodies["60133"]["instruments"]}
    assert sensors["GLM"]["calibration"][0]["register"] == "test"
    assert bodies["IU.ADK"]["instruments"][0]["calibration"][0]["value"] == 12
    for bad in (
        dict(example, body="unregistered"),
        dict(example, instrument="SEIS"),
        dict(example, register="test"),
        dict(example, value=float("nan")),
        example,
    ):
        with pytest.raises(ValueError):
            publish([example, bad])
        assert repo.lookup_branch("main") == atlas.snapshot
    path.unlink()
    assert Atlas(repo, ingest(repo, source)).operations() is None
    assert atlas.health("60133").sizes["obs"] == 2
