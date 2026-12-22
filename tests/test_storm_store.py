"""The detailed flash cases are optional and versioned independently of weekly data."""

import json
import shutil

import icechunk as ic
import pytest

from constellation_insights.storage.store import (
    SAMPLES,
    Atlas,
    ingest,
    storm_observations,
)


@pytest.fixture
def doc():
    window = {"start": "2026-12-15T07:00:00Z", "end": "2026-12-15T08:00:00Z"}
    flash = {"lat": 1, "lon": 2, "platform": "GOES-19"}
    return {
        "title": "Test storms",
        "agency": "NOAA",
        "variable": "Radiant energy",
        "unit": "fJ",
        "source_url": "https://example.org",
        "description": "Test data",
        "storms": [
            {**window, "id": "a", "title": "A", "center": [1, 2]},
            {**window, "id": "b", "title": "B", "center": [3, 4]},
        ],
        "records": [
            {
                **flash,
                "storm": "b",
                "time": "2026-12-15T02:30:00-05:00",
                "label": "later",
                "value": 2,
                "lat": 3,
                "lon": 4,
            },
            {
                **flash,
                "storm": "a",
                "time": window["start"],
                "label": "first",
                "value": 1,
            },
        ],
    }


@pytest.fixture
def source(tmp_path):
    return shutil.copytree(
        SAMPLES, tmp_path / "data", ignore=shutil.ignore_patterns("storms.json")
    )


def test_optional_storm_group_is_added_sorted_and_removed_per_snapshot(source, doc):
    repo = ic.Repository.create(ic.in_memory_storage())
    old = Atlas(repo, ingest(repo, source))
    file = source / "storms.json"
    file.write_text(json.dumps(doc))
    cases = Atlas(repo, ingest(repo, source))
    assert ingest(repo, source) == cases.snapshot
    file.unlink()
    latest = Atlas(repo, ingest(repo, source))

    assert old.storms() is None
    assert latest.storms() is None
    # Two isolated flashes are valid inputs but produce no storm clusters.
    assert all(p["kind"] != "storms" for p in cases.products())
    ds = cases.storms()
    assert ds.attrs["storms"] == doc["storms"]
    assert ds.time.to_index().is_monotonic_increasing
    assert ds.storm.dims == ("obs",)
    assert ds.storm.values.tolist() == ["a", "b"]
    assert ds.label.values.tolist() == ["first", "later"]
    assert ds.lat.values.tolist() == [1, 3]


def test_invalid_storm_window_does_not_publish_other_changes(source, doc):
    repo = ic.Repository.create(ic.in_memory_storage())
    file = source / "storms.json"
    file.write_text(json.dumps(doc))
    before = ingest(repo, source)
    weather = source / "samples/weather.json"
    weather.write_text(weather.read_text() + "\n")
    doc["records"][0]["time"] = doc["storms"][1]["end"]
    file.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="outside"):
        ingest(repo, source)
    assert repo.lookup_branch("main") == before


@pytest.mark.parametrize(
    ("section", "change"),
    [
        ("storms", {"id": "b"}),
        ("storms", {"id": ""}),
        ("storms", {"title": ""}),
        ("storms", {"center": [91, 3]}),
        ("storms", {"start": "2026-12-15T08:00:00Z"}),
        ("storms", {"end": "2026-12-15T08:00:00"}),
        ("records", {"lat": -91}),
        ("records", {"storm": "unknown"}),
        ("records", {"storm": "a"}),  # b has no observations
        ("records", {"time": "2026-12-15T06:59:59Z"}),
    ],
)
def test_invalid_storm_catalog_or_flash_is_rejected(doc, section, change):
    doc[section][0].update(change)
    with pytest.raises(ValueError):
        storm_observations(doc)
