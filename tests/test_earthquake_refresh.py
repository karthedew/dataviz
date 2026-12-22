"""USGS event selection and earthquake metadata for older and newer snapshots."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from constellation_insights.storage.store import SAMPLES, observations

END = datetime(2026, 12, 16, 4, tzinfo=UTC)


def test_global_origin_keeps_fields_and_filters_week_and_magnitude(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "scripts/observations"))
    import earthquake

    def event(when, mag, kind="earthquake"):
        return {
            "id": "example",
            "properties": {
                "type": kind,
                "mag": mag,
                "time": int(when.timestamp() * 1000),
                "place": None,
                "url": "https://example.org/event",
            },
            "geometry": {"coordinates": [-110, 42, -1.95]},
        }

    features = [
        event(END - timedelta(days=7), 2.8),
        event(END + timedelta(seconds=1), 3),
        event(END, 2.4),
        event(END, 2.5, "quarry blast"),
        event(END, None),
        event(END, 2.5),
    ]
    monkeypatch.setattr(
        earthquake, "fetch", lambda url: json.dumps({"features": features})
    )
    (row,) = earthquake.earthquake(END)["records"]
    assert row == {
        "label": "example",
        "time": "2026-12-16T04:00:00.000Z",
        "value": 2.5,
        "lon": -110,
        "lat": 42,
        "depth_km": -1.95,
        "url": "https://example.org/event",
    }


def test_store_aligns_optional_depths_and_links_by_time():
    sample = json.loads((SAMPLES / "samples" / "earthquake.json").read_text())
    rows = sample["records"][:2]
    ds = observations({**sample, "records": rows[::-1]})
    assert ds.depth_km.values.tolist() == [r["depth_km"] for r in rows]
    assert ds.depth_km.attrs["units"] == "km"
    assert ds.url.values.tolist() == [r["url"] for r in rows]
    for row in rows:
        row.pop("depth_km")
        row.pop("url")
    legacy = observations({**sample, "records": rows})
    assert "url" not in legacy and "depth_km" not in legacy


@pytest.mark.parametrize("change", [{"depth_km": float("inf")}, {"url": "file:///tmp"}])
def test_reject_invalid_origin_metadata(change):
    sample = json.loads((SAMPLES / "samples" / "earthquake.json").read_text())
    sample["records"][0].update(change)
    with pytest.raises(ValueError):
        observations(sample)
