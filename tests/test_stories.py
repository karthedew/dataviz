"""The stories and linked visualizations must always identify the same rows."""

import json
from datetime import datetime

import pytest

from constellation_insights.config.catalog import STUDIES
from constellation_insights.science.stories import weekly_story
from constellation_insights.storage.store import SAMPLES


def reading(value, minutes=0, label="A", **fields):
    return {"time": minutes * 60_000, "value": value, "label": label, **fields}


@pytest.mark.parametrize("kind", STUDIES)
def test_weekly_story_and_singleton_slice(kind):
    doc = json.loads((SAMPLES / "samples" / f"{kind}.json").read_text())
    rows = doc["records"]
    for r in rows:
        r["time"] = int(datetime.fromisoformat(r["time"]).timestamp() * 1000)
    for sample in (rows, rows[:1]):
        story = weekly_story(kind, sample)
        json.dumps(story, allow_nan=False)
        assert len(story["chapters"]) == 3
        daily, frequency, _ = story["chapters"]
        assert sorted(i for b in daily["bins"] for i in b["indices"]) == list(
            range(len(sample))
        )
        for c in story["chapters"]:
            assert c["title"] and c["text"] and c["metric"]
            assert 1 <= len(c["bins"]) <= 8
            if c["focus"] is not None:
                assert c["bins"][c["focus"]]["indices"]
            for b in c["bins"]:
                assert b["value"] >= 0
                assert all(0 <= i < len(sample) for i in b["indices"])
        if kind != "weather":
            counts = [b["value"] for b in frequency["bins"]]
            assert counts == sorted(counts, reverse=True)


def test_daily_activity_thresholds_and_depths_use_original_indices():
    rows = [
        reading(5, 1440, depth_km=300),
        reading(2.5, 1439, depth_km=-1),
        reading(6, 1441, depth_km=70),
    ]
    daily, frequency, depth = weekly_story("earthquake", rows)["chapters"]
    assert [b["indices"] for b in daily["bins"]] == [[1], [0, 2]]
    assert frequency["bins"][frequency["focus"]]["indices"] == [0, 2]
    assert [b["indices"] for b in depth["bins"]] == [[1], [], [], [2], [], [0]]
    del rows[0]["depth_km"]
    older = weekly_story("earthquake", [dict(r, lat=0) for r in rows])
    assert older["chapters"][2]["metric"] == "Observations by latitude"


def test_weather_bars_count_sites_and_link_all_their_temperatures():
    rows = [reading(-1), reading(0), reading(5, label="B"), reading(-10, label="C")]
    _, freezing, spans = weekly_story("weather", rows)["chapters"]
    assert [b["value"] for b in freezing["bins"]] == [1, 0, 0, 1, 0, 1]
    assert freezing["bins"][3]["indices"] == [0, 1]
    assert spans["bins"][0] == {"label": "A", "indices": [0, 1], "value": 1}


def test_heat_cells_match_sampling_grid_west_of_prime_meridian():
    rows = [
        reading(value, lat=1, lon=lon) for value, lon in [(5, -0.5), (2, 0), (3, -5)]
    ]
    daily, _, cells = weekly_story("fire", rows)["chapters"]
    assert daily["bins"][0]["value"] == 5
    assert [b["indices"] for b in cells["bins"][:2]] == [[1], [0, 2]]
    assert cells["bins"][1]["value"] == 1


def test_solar_changes_never_bridge_unobserved_quarters():
    rows = [reading(5, 15), reading(2, 14), reading(100, 45), reading(90, 71)]
    changes = weekly_story("space_weather", rows)["chapters"][2]
    assert [b["indices"] for b in changes["bins"]] == [[2, 3], [1, 0]]
    assert [b["value"] for b in changes["bins"]] == [10, 3]
