import json
import shutil

import icechunk as ic
import numpy as np
import pytest
import xarray as xr

from constellation_insights.config.catalog import STUDIES
from constellation_insights.storage.store import SAMPLES, Atlas, ingest


@pytest.fixture
def repo(monkeypatch):
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_SNAPSHOT", raising=False)
    return ic.Repository.create(ic.in_memory_storage())


@pytest.fixture
def source(tmp_path):
    return shutil.copytree(SAMPLES, tmp_path / "data")


def replace_rows(source, slug, *changes):
    path = source / "samples" / f"{slug}.json"
    doc = json.loads(path.read_text())
    doc["records"] = [doc["records"][0] | change for change in changes]
    path.write_text(json.dumps(doc))


def test_first_open_ingests_one_complete_snapshot(repo):
    atlas = Atlas(repo)
    assert atlas.snapshot == ingest(repo) == repo.lookup_branch("main")
    tracks = atlas.read("orbits")
    assert tracks.time.values[-1] - tracks.time.values[0] == np.timedelta64(7, "D")
    assert atlas.read("stations").sizes["station"] > 0
    for slug in STUDIES:
        doc = json.loads((SAMPLES / "samples" / f"{slug}.json").read_text())
        study = atlas.study(slug)
        assert study.sizes["obs"] == len(doc["records"])
        assert study.value.attrs["units"] == doc["unit"]
        assert study.time.to_index().is_monotonic_increasing
    assert "lat" not in atlas.study("space_weather").coords


def test_changed_feed_preserves_pinned_reads(repo, source):
    before = Atlas(repo)
    original = before.study("weather").load()
    replace_rows(source, "weather", {"value": 17.25})
    updated = ingest(repo, source)
    assert updated != before.snapshot
    assert ingest(repo, source) == updated
    assert Atlas(repo).study("weather").value.item() == 17.25
    xr.testing.assert_identical(before.study("weather"), original)
    xr.testing.assert_identical(Atlas(repo, before.snapshot).study("weather"), original)
    xr.testing.assert_identical(
        before.study("lightning"), Atlas(repo).study("lightning")
    )


def test_invalid_feed_prevents_partial_publish(repo, source):
    original = ingest(repo)
    replace_rows(source, "weather", {"value": 17.25})
    replace_rows(source, "lightning", {"lat": 91})
    with pytest.raises(ValueError, match="latitude"):
        ingest(repo, source)
    assert repo.lookup_branch("main") == original
    assert ingest(repo) == original


def test_daily_counts_align_utc_dates_and_preserve_gaps(repo, source):
    replace_rows(
        source,
        "weather",
        {"time": "2026-12-11T01:00:00Z"},
        {"time": "2026-12-10T21:00:00-05:00"},
        {"time": "2026-12-09T01:00:00Z"},
    )
    replace_rows(source, "earthquake", {"time": "2026-12-10T13:00:00Z"})
    atlas = Atlas(repo, ingest(repo, source))
    counts = atlas.daily_counts(["weather", "earthquake"])
    np.testing.assert_array_equal(
        counts.day, np.arange("2026-12-09", "2026-12-12", dtype="datetime64[D]")
    )
    np.testing.assert_array_equal(counts.weather, [1, np.nan, 2])
    np.testing.assert_array_equal(counts.earthquake, [np.nan, 1, np.nan])
