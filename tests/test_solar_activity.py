"""The restored lower plots keep source coverage, IDs and independent wind bins."""

import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

import constellation_insights as ci
from notebooks.phenomenologies.space_weather import activity, solar

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def payload(monkeypatch):
    monkeypatch.setattr(
        ci.ui, "solar_activity", lambda events, wind: (events, wind), raising=False
    )
    return activity.view


def test_flare_plots_keep_unlocated_events_and_actual_catalog_coverage(payload):
    week = solar.load()
    start = pd.Timestamp("2026-12-09T04:00Z").to_pydatetime()
    end = pd.Timestamp("2026-12-16T04:00Z").to_pydatetime()
    shown = solar.within(week, start, end)
    events, wind = payload(shown)
    assert events["start"] == start.isoformat()
    assert events["end"] == end.isoformat()
    assert {e["id"] for e in events["events"]} == set(shown.flares.id)
    unlocated = set(shown.flares.loc[shown.flares.lat.isna(), "id"])
    assert unlocated and unlocated <= {e["id"] for e in events["events"]}
    assert events["coverage"] == [
        [int(week.start.timestamp() * 1000), int(week.end.timestamp() * 1000)]
    ]
    assert events["coverage"][0][0] > int(start.timestamp() * 1000)
    assert wind["start"] == int(start.timestamp() * 1000)
    assert wind["step"] == 600_000
    assert len(wind["speed"]) == len(wind["bz"]) == 7 * 24 * 6
    json.dumps({"events": events, "wind": wind}, allow_nan=False)


def test_wind_bins_keep_partial_boundaries_gaps_zeroes_and_independent_feeds(
    payload, tmp_path
):
    samples = tmp_path / "data/samples"
    samples.mkdir(parents=True)
    catalog = {
        "start": "2026-12-09T00:00Z",
        "end": "2026-12-10T00:00Z",
    }
    (tmp_path / "data/solar_events.json").write_text(json.dumps(catalog))

    def write(name, minutes, values):
        first = pd.Timestamp(catalog["start"])
        document = {
            "title": name,
            "agency": "NOAA SWPC",
            "source_url": "https://example.org",
            "description": "Test feed",
            "variable": name,
            "unit": "km/s" if name == "solar_wind" else "nT",
            "records": [
                {
                    "time": (first + pd.Timedelta(minutes=minute)).isoformat(),
                    "value": value,
                    "label": "L1",
                    "lat": None,
                    "lon": None,
                }
                for minute, value in zip(minutes, values, strict=True)
            ],
        }
        (samples / f"{name}.json").write_text(json.dumps(document))

    write("solar_wind", [0, 5, 9, 40, 45], [999, 400, 440, 390, 999])
    write("imf_bz", [10, 14, 29], [-2, 2, -3])
    shown = SimpleNamespace(
        start=pd.Timestamp("2026-12-09T00:05Z").to_pydatetime(),
        end=pd.Timestamp("2026-12-09T00:45Z").to_pydatetime(),
        flares=pd.DataFrame(columns=["id", "peak", "class"]),
    )
    events, wind = payload(shown, root=tmp_path)
    assert events["events"] == []
    assert wind["start"] == int(pd.Timestamp(catalog["start"]).timestamp() * 1000)
    assert wind["speed"] == [420, None, None, None, 390]
    assert wind["bz"] == [None, 0, -3, None, None]
    json.dumps(wind, allow_nan=False)


def test_interval_without_wind_observations_stays_a_gap(payload):
    week = solar.load()
    shown = solar.within(
        week,
        pd.Timestamp("2026-12-17T00:00Z").to_pydatetime(),
        pd.Timestamp("2026-12-17T00:30Z").to_pydatetime(),
    )
    events, wind = payload(shown)
    assert events["events"] == []
    assert wind["speed"] == wind["bz"] == [None, None, None]
