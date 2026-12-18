"""Exercise GOES pairing, region matching and independent NOAA forecast issues offline."""

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
XRA = {
    "type": "XRA",
    "observatory": "G18",
    "bin": 33,
    "begin_datetime": "2026-12-11T09:55:00",
    "max_datetime": "2026-12-11T10:00:00",
    "end_datetime": "2026-12-11T10:05:00",
    "particulars1": "C2.1",
    "region": 1234,
    "location": "",
}
REGION = {
    "observed_date": "2026-12-10",
    "region": 1234,
    "location": "S01E49",
    "area": 40,
    "number_spots": 7,
    "mag_class": "BG",
    "spot_class": "Dai",
}


@pytest.fixture
def swpc(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    from scripts.observations import solar_events

    return solar_events


def test_report_locations_and_ambiguities(swpc):
    start = swpc.stamp("2026-12-09T14:00:00Z")
    end = start + 7 * swpc.DAY
    reports = swpc.region_reports(
        [REGION, REGION | {"location": "S07W0*"}, REGION | {"location": "N07W95"}],
        start,
        end,
    )
    assert len(reports) == 1
    assert reports[0]["time"] == "2026-12-11T00:00:00Z"
    assert (reports[0]["lat"], reports[0]["lon"]) == (-1, -49)
    optical = XRA | {"type": "FLA", "location": "N03W09", "quality": "3"}
    for other in (
        optical | {"bin": 34},
        optical | {"region": 9876},
        optical | {"max_datetime": "2026-12-11T10:01:00"},
    ):
        (event,) = swpc.flare_events([XRA, other], reports, start, end)
        assert event["position_source"] == "region"
        assert event["location"] == "S01E49"
        assert event["region_time"] == reports[0]["time"]
    (event,) = swpc.flare_events([XRA, optical], reports, start, end)
    assert event["position_source"] == "optical"
    assert (event["lat"], event["lon"]) == (3, 9)
    (event,) = swpc.flare_events(
        [XRA | {"location": "N07W90"}, optical], reports, start, end
    )
    assert event["position_source"] == "event"
    assert (event["lat"], event["lon"]) == (7, 90)


def test_unknowable_positions_and_window_edges(swpc):
    end = swpc.stamp("2026-12-11T10:03:00Z")
    start = swpc.stamp(XRA["max_datetime"])
    reports = swpc.region_reports(
        [REGION | {"observed_date": "2026-12-09"}], end - 7 * swpc.DAY, end
    )
    for row in [XRA, XRA | {"region": None}, XRA | {"region": 1235}]:
        (event,) = swpc.flare_events(
            [row, row | {"max_datetime": swpc.iso(end)}], reports, start, end
        )
        assert event["position_source"] is event["lat"] is event["lon"] is None
        assert event["region_time"] is event["end"] is None


def test_pair_only_corresponding_xray_peaks(swpc):
    end = swpc.stamp("2026-12-12")
    rows = [
        XRA
        | {
            "observatory": "G19",
            "particulars1": "C1.9",
            "max_datetime": "2026-12-11T09:59:00",
        },
        XRA,
        XRA | {"max_datetime": "2026-12-11T11:00:00", "end_datetime": None},
    ]
    events = swpc.flare_events(rows, [], end - swpc.DAY, end)
    assert [r["class"] for r in events] == ["C2.1", "C2.1"]
    assert events[0]["id"] != events[1]["id"]


def test_forecast_joins_by_date_across_years_and_preserves_issue_times(swpc):
    predictions = """:Issued: 2026 Dec 31 2200 UTC
:Prediction_dates:   2027 Jan 01   2027 Jan 02   2027 Jan 03
:Whole_Disk_Flare_Prob:
Class_M     15 10 5
Class_X     1 1 0
Proton      4 2 1
"""
    outlook = """:Issued: 2026 Dec 31 1230 UTC
        Dec 31    Jan 01    Jan 02
00-03UT 2.67 3.33 2.00
03-06UT 2.00 5.00 (G1) 1.00
06-09UT 2.00 2.00 2.00
09-12UT 2.00 2.00 2.00
12-15UT 2.00 2.00 2.00
15-18UT 2.00 2.00 2.00
18-21UT 2.00 2.00 2.00
21-00UT 2.00 2.00 2.33
"""
    result = swpc.forecast(predictions, outlook)
    assert result["issued"] == "2026-12-31T22:00:00Z"
    assert result["kp_issued"] == "2026-12-31T12:30:00Z"
    assert len(result["kp_intervals"]) == 24
    assert result["kp_intervals"]["2027-01-01T03:00:00Z"] == 5
    assert [day["kp"] for day in result["days"]] == [5, 2.33, None]
    assert [day["m"] for day in result["days"]] == [15, 10, 5]
    assert [day["x"] for day in result["days"]] == [1, 1, 0]
    assert all(day["c"] is None for day in result["days"])
    with pytest.raises(ValueError):
        swpc.forecast(predictions.replace("15 10 5", "120 10 5"), outlook)
    with pytest.raises(ValueError):
        swpc.forecast(predictions, outlook.replace("2.33", "10.00"))


def test_bundled_region_references_and_identifiers():
    doc = json.loads((ROOT / "data/solar_events.json").read_text())
    regions = {(r["id"], r["time"]): r for r in doc["regions"]}
    events = doc["events"]
    assert len({e["id"] for e in events}) == len(events)
    for event in events:
        if event["region_time"]:
            region = regions[event["region"], event["region_time"]]
            if event["position_source"] == "region":
                assert event["location"] == region["location"]
        if event["location"] is None:
            assert event["lat"] is event["lon"] is event["position_source"] is None
