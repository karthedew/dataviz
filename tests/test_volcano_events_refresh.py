"""Offline excerpts from overlapping Hawaiʻi USGS searches and NOAA-20 overpasses."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

CENTERS = [{"lat": 19.421, "lon": -155.287}, {"lat": 19.475, "lon": -155.608}]
START = datetime(2026, 12, 9, 4, tzinfo=UTC)
END = datetime(2026, 12, 16, 4, tzinfo=UTC)
PIXELS = b"""latitude,longitude,acq_date,acq_time,satellite,confidence,frp
46.48026,-122.05054,2026-12-09,0930,N20,nominal,0.43
19.41538,-155.27893,2026-12-10,1240,N20,nominal,0.97
19.41472,-155.27582,2026-12-10,1240,N20,nominal,1.19
19.40413,-155.28728,2026-12-11,2333,N20,high,142.16
19.40104,-155.27539,2026-12-15,2358,N20,low,19.82
"""


@pytest.fixture
def refresh(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "scripts/observations"))
    import volcano_events

    return volcano_events


def test_overlapping_searches_retain_each_earthquake_once(refresh, monkeypatch):
    properties = {
        "mag": 2.42,
        "place": "4 km SW of Pāhala, Hawaii",
        "time": 1797381774300,
        "type": "earthquake",
        "url": "https://earthquake.usgs.gov/earthquakes/eventpage/hv75085357",
    }
    coords = [-155.508499145508, 19.1791667938232, 31.4400005340576]
    event = {
        "id": "hv75085357",
        "properties": properties,
        "geometry": {"coordinates": coords},
    }

    def response(url):
        assert "maxradiuskm=50" in url and "minmagnitude" not in url
        return json.dumps({"features": [event]}).encode()

    monkeypatch.setattr(refresh, "fetch", response)
    (row,) = refresh.earthquakes(CENTERS, START, END)["records"]
    assert [row["lon"], row["lat"], row["depth_km"]] == coords
    assert row["value"] == 2.42 and row["url"] == properties["url"]


def test_thermal_preserves_neighboring_pixels_and_filters_by_confidence_and_radius(
    refresh,
):
    rows = refresh.thermal(CENTERS, START, END, PIXELS)["records"]
    assert [r["value"] for r in rows] == [0.97, 1.19, 142.16]
    assert rows[0]["time"] == rows[1]["time"]
    assert all(r["platform"] == "NOAA-20" for r in rows)


def test_stale_rolling_file_cannot_replace_saved_week(refresh):
    with pytest.raises(ValueError, match="FIRMS dates"):
        refresh.thermal(CENTERS, START, END.replace(day=17), PIXELS)
