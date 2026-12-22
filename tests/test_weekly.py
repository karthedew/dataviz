"""Cut a week out of a small lake and publish it like the hourly run does."""

import json
import sys
import threading
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
import test_pipeline
from test_pipeline import CSV, plain

from constellation_insights.cli import legacy as cli
from constellation_insights.collection import pipeline
from constellation_insights.config.catalog import STUDIES
from constellation_insights.config.declare import load
from constellation_insights.config.registry import load_registry
from constellation_insights.publishing import (
    jobs,
    weekly,
    weekly_common,
    weekly_events,
    weekly_health,
)
from constellation_insights.storage import lake, store
from constellation_insights.storage.contract import build
from constellation_insights.storage.store import Atlas, repository

ROOT = pipeline.ROOT
feed = test_pipeline.feed
END = datetime(2026, 12, 16, 12, tzinfo=UTC)
START = END - timedelta(days=7)
SOURCES = load(ROOT)[0].sources


def at(**ago) -> datetime:
    return END - timedelta(**ago)


def written(time, form):
    """A time as the feed writes it."""
    if form == "ms":
        return time.timestamp() * 1000
    return time.strftime(form) if form else time.isoformat()


def put(id, *rows, **same):
    """Store rows given as dicts. `same` holds what they have in common."""
    owner, short = id.split("/")
    decls = SOURCES[owner].datasets
    rows = [same | row for row in rows]
    columns = {}
    for name, column in decls[short].columns.items():
        if not column.from_:
            continue
        empty = "" if name in ("label", "url", "confidence", "instrument") else None
        values = [row.get(name, empty) for row in rows]
        columns[name] = [
            written(v, column.format) if isinstance(v, datetime) else v for v in values
        ]
    stored, rejects = build(decls[short], columns)
    assert not rejects
    lake.write(owner, {short: stored}, decls, meta={})


def track(norad, step=3, skip=None):
    """A week of positions, with a wrong one between those that are wanted."""
    minutes = [m for m in range(0, 7 * 1440 + 1, step) if m != skip]
    place = {"lat": 0.00012, "lon": -75.19312, "elevation": 35787042.0}
    rows = [{"time": START + timedelta(minutes=m)} | place for m in minutes]
    rows.append({"time": START + timedelta(minutes=1)} | place | {"lat": 80.0})
    put("celestrak_gp/ephemeris", *rows, platform=norad, predicted=False)
    put(
        "celestrak_gp/elements",
        {"time": at(days=3), "mean_motion": 1.5},
        {"time": at(days=1), "mean_motion": 1.25},
        {"time": at(days=-1), "mean_motion": 1.75},
        platform=norad,
        norad=norad,
        bstar=0.0,
        perigee=35780.0,
        apogee=35790.0,
        inclination=0.1,
        object_id="2024-119A",
    )


def flashes(id, start, count, spacing=0.05, **more):
    same = {"platform": "GOES-19", "instrument": "GLM", "lat": 1.0, "lon": -60.0}
    same |= {"energy": 2.5e-15, "area": 1.0, "duration": 0.1, "quality": 0}
    times = [start + timedelta(seconds=i * spacing) for i in range(count)]
    rows = [{"time": time, "flash": i} for i, time in enumerate(times)]
    put(id, *rows, **(same | more))


def granules(start, count, platform="GOES-19"):
    times = [start + timedelta(seconds=20 * i) for i in range(count)]
    put(
        "noaa_glm/granules",
        *(
            {"time": t, "end": t, "created": t, "received": t, "object": str(t)}
            for t in times
        ),
        platform=platform,
        instrument="GLM",
        product="GLM-L2-LCFA",
        bytes=1,
        latency_s=20.0,
        flashes=0,
    )


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_LAKE", str(tmp_path / "lake"))
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORE", str(tmp_path / "atlas"))
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_SNAPSHOT", raising=False)


def feeds(*keys):
    """The documents of some feeds, as they go into the batch."""
    names, reader = weekly._bodies(load_registry()), lake.Lake()
    docs = [
        weekly.RULES[key](reader, START, END, names)
        if key in weekly.RULES
        else weekly.supplemental(reader, START, END, names, key)
        for key in keys
    ]
    return docs if len(keys) > 1 else docs[0]


def short(doc, *fields):
    """Some fields of each record, with the time in hours before the end."""
    return [
        (
            round((END - datetime.fromisoformat(row["time"])) / timedelta(hours=1), 3),
            *(row.get(field) for field in fields),
        )
        for row in doc["records"]
    ]


def test_orbits_take_complete_satellites_and_the_elements_in_force(caplog):
    track(60133)
    track(43013, skip=300)
    doc = weekly.orbits(lake.Lake(), START, END, load_registry())
    (goes,) = doc["satellites"]
    assert (goes["id"], goes["name"], doc["step_seconds"]) == ("60133", "GOES-19", 180)
    assert len(goes["positions"]) == 3361
    assert {tuple(p) for p in goes["positions"]} == {(-75.19312, 0.00012, 35787.042)}
    assert goes["elements"]["MEAN_MOTION"] == 1.25
    assert goes["elements"]["NORAD_CAT_ID"] == 60133
    assert goes["epoch"] == goes["elements"]["EPOCH"] + "Z"
    assert "NOAA-20 is left out, with 3360 of 3361 positions" in caplog.text
    # The old batches name the same facts, and the store reads nothing else.
    sample = json.loads((store.SAMPLES / "orbits.json").read_text())
    assert doc.keys() == sample.keys()
    assert goes["elements"].keys() <= sample["satellites"][0]["elements"].keys()


def test_stations_are_those_open_at_the_end():
    put(
        "earthscope_iu/stations",
        {"station": "OLD", "time": at(days=5000), "end": at(days=1)},
        {"station": "ADK", "time": at(days=5000), "end": at(days=4000)},
        {"station": "ADK", "time": at(days=4000), "label": "Adak"},
        {"station": "NEW", "time": at(days=-1)},
        lat=1.0,
        lon=2.0,
        elevation=3.0,
    )
    doc = weekly.stations(lake.Lake(), START, END)
    assert doc["stations"] == [{"id": "IU.ADK", "name": "Adak", "lat": 1.0, "lon": 2.0}]
    assert END.date().isoformat() in doc["description"]


def test_expiry_uses_station_closures_so_open_inventory_survives():
    put(
        "earthscope_iu/stations",
        {"station": "OPEN", "time": at(days=5000)},
        {"station": "OLD", "time": at(days=5000), "end": at(days=366)},
        {"station": "EDGE", "time": at(days=5000), "end": at(days=365)},
        lat=1.0,
        lon=2.0,
        elevation=3.0,
    )
    lake.maintain("earthscope_iu", SOURCES["earthscope_iu"].datasets, END)
    assert set(lake.Lake().read("earthscope_iu/stations").station.values) == {
        "OPEN",
        "EDGE",
    }
    assert [s["id"] for s in weekly.stations(lake.Lake(), START, END)["stations"]] == [
        "IU.OPEN"
    ]


def test_atlas_maintenance_preserves_boundary_and_custom_references():
    repo = repository()
    snapshot = repo.lookup_branch("main")
    now = END.replace(hour=0)
    for branch in (
        "week-2025-12-15T23Z",
        "week-2025-12-16T00Z",
        "week-2024-12-16T00Z-pin",
    ):
        repo.create_branch(branch, snapshot)
    for tag in (
        "atlas-day-2025-12-15",
        "atlas-day-2025-12-16",
        "atlas-day-2025-02-30",
        "custom",
    ):
        repo.create_tag(tag, snapshot)
    before = repo.list_branches(), repo.list_tags()
    preview = jobs.maintain_atlas(now, dry_run=True)
    assert preview["expired_branches"] == ["week-2025-12-15T23Z"]
    assert preview["expired_tags"] == ["atlas-day-2025-12-15"]
    assert (repo.list_branches(), repo.list_tags()) == before
    jobs.maintain_atlas(now)
    assert repo.list_branches() == before[0] - set(preview["expired_branches"])
    assert repo.list_tags() == before[1] - set(preview["expired_tags"])
    assert repo.lookup_branch("main") == snapshot
    assert not jobs.maintain_atlas(now)["expired_tags"]


def test_weather_keeps_the_last_report_of_each_three_hours():
    same, nowhere = {"lat": 1.0, "lon": 2.0}, {"lat": None, "lon": None}
    put(
        "iem_metar/reports",
        {"time": END, "temperature": 5.0, "wind_speed": None},
        {"time": at(hours=1), "temperature": 4.0, "wind_speed": 10.0},
        {"time": at(hours=3), "temperature": 3.0, "wind_speed": 20.0},
        {"time": at(hours=1), "temperature": 9.0, "station": "KDEN"},
        {"time": at(hours=1), "temperature": 9.0, "station": "KSEA"} | nowhere,
        **({"station": "KJFK", "elevation": 1.0} | same),
    )
    put(
        "iem_metar/reports_3h",
        {"time": at(hours=3), "temperature": 99.0 - 50},  # collected since
        {"time": at(hours=30), "temperature": 1.0},
        {"time": START, "temperature": 0.0},
        **({"station": "KJFK"} | same),
    )
    weather, wind = feeds("weather", "wind_speed")
    assert short(weather, "body", "value", "instrument") == [
        (30, "KJFK", 1, "TEMP"),
        (3, "KJFK", 3, "TEMP"),
        (1, "KDEN", 9, "TEMP"),
        (0, "KJFK", 5, "TEMP"),
    ]
    assert "Up to 15 December 2026 at 06:00 UTC" in weather["description"]
    hole = "no readings from 15 December 2026 at 06:00 UTC to 16 December 2026 at 09:00 UTC."
    assert weather["description"].endswith(hole)
    # The newest report has no wind, so the one before it is the last that has.
    assert short(wind, "body", "value") == [(3, "KJFK", 10.2889), (1, "KJFK", 5.14444)]
    assert "begin on 16 December 2026 at 09:00 UTC" in wind["description"]


def test_lightning_is_sampled_like_the_old_collector():
    flashes("noaa_glm/flashes", at(hours=6), 400)
    flashes("noaa_glm/flashes", at(hours=5), 50)  # not one of the third hours
    flashes("noaa_glm/flashes", at(minutes=10), 5)
    flashes("noaa_glm/flashes", at(hours=3), 5, quality=1)
    flashes("noaa_glm/flashes", at(hours=3), 5, platform="GOES-18")
    granules(at(hours=6), 6)
    granules(at(hours=3), 1)
    flashes("noaa_glm/weekly_sample", at(hours=6), 7)  # collected since
    flashes("noaa_glm/weekly_sample", at(hours=3), 7)  # a quiet file was read
    flashes("noaa_glm/weekly_sample", at(hours=100), 7)
    doc = feeds("lightning")
    hours = [row[0] for row in short(doc)]
    assert len(hours) == 7 + 110 + 5
    assert sum(h > 90 for h in hours) == 7
    assert sum(5.99 < h <= 6 for h in hours) == 110
    labels = [row["label"] for row in doc["records"][7:117]]
    assert (labels[0], labels[1]) == ("GOES-19 GLM · 0", "GOES-19 GLM · 3")
    assert labels[-1] == "GOES-19 GLM · 396"
    assert {row["body"] for row in doc["records"]} == {"60133"}


def faulty(hours, count=60, **more):
    """A pixel that flashes by itself. Its place drifts a little from hour to hour."""
    for hour in hours:
        spot = {"lat": 21.3 + hour * 0.002, "lon": -28.7 - hour * 0.002}
        flashes("noaa_glm/flashes", at(hours=hour), count, **(spot | more))


def test_a_faulty_pixel_is_no_lightning():
    faulty((3, 6, 9))
    granules(at(hours=3), 6)
    for hour in (3, 6, 9):  # a storm of the same strength elsewhere
        times = [at(hours=hour) + timedelta(seconds=i / 10) for i in range(60)]
        rows = [
            {"time": t, "flash": 900 + i, "lat": 5 + 0.1 * np.sin(i), "lon": -60.0}
            for i, t in enumerate(times)
        ]
        same = {"platform": "GOES-19", "instrument": "GLM", "energy": 1e-14}
        put("noaa_glm/flashes", *rows, quality=0, area=1.0, duration=0.1, **same)
    # The old sample has the pixel too.
    old = {"lat": 21.28, "lon": -28.69}
    flashes("noaa_glm/weekly_sample", at(hours=60), 5, **old)
    flashes("noaa_glm/weekly_sample", at(hours=63), 5)
    sample, rate = feeds("lightning", "lightning_rate")
    assert len(sample["records"]) == 3 * 60 + 5
    assert all(row["lat"] < 6 for row in sample["records"])
    assert "Flashes at 21.3° N 28.7° W (GOES-19) are left out" in sample["description"]
    assert short(rate, "value") == [(3, 30)]


def test_a_faulty_pixel_is_found_where_four_search_cells_meet():
    for hour in (3, 6, 9):
        corners = [(y, x) for y in (-0.004, 0.004) for x in (-0.004, 0.004)]
        for i, (y, x) in enumerate(corners):
            spot = {"lat": 20.25 + y, "lon": -30.25 + x}
            flashes(
                "noaa_glm/flashes", at(hours=hour) + timedelta(minutes=i), 6, **spot
            )
    found = weekly_common.faulty_pixels(lake.Lake(), "GOES-19", START, END)
    assert found.round(2).tolist() == [[20.25, -30.25]]


def test_two_hours_at_one_point_are_not_yet_a_fault():
    faulty((3, 6))
    granules(at(hours=3), 6)
    sample = feeds("lightning")
    assert len(sample["records"]) == 120
    assert "left out" not in sample["description"]


def test_flash_rate_counts_only_what_was_observed():
    flashes("noaa_glm/flashes", at(hours=6), 400)
    flashes("noaa_glm/flashes", at(hours=5.999), 400, quality=1)
    granules(at(hours=6), 6)
    granules(at(hours=4), 3, platform="GOES-18")
    doc = feeds("lightning_rate")
    assert short(doc, "platform", "value", "label", "instrument") == [
        (6, "GOES-19", 200, "GOES-19 GLM · 2 min observed", "GLM"),
        (4, "GOES-18", 0, "GOES-18 GLM · 1 min observed", "GLM"),
    ]


def test_fire_keeps_the_strongest_of_each_cell():
    place = {"lat": 11.0, "lon": -61.0, "confidence": "nominal", "satellite": "N20"}
    live = place | {"platform": "N20", "scan": 1.0, "track": 1.0, "daynight": "D"}
    put(
        "nasa_firms/detections",
        {"time": at(hours=1), "frp": 5.0},
        {"time": at(hours=2), "frp": 8.0, "confidence": "high"},
        {"time": at(hours=3), "frp": 7.0, "lat": 9.0},
        {"time": at(hours=6), "frp": 1.0},  # the interval before
        {"time": at(hours=1), "frp": 90.0, "platform": "N21"},
        {"time": at(hours=1), "frp": 0.0, "lat": 50.0},
        **live,
    )
    put(
        "nasa_firms/detections_thinned",
        {"time": at(hours=2), "frp": 100.0, "lat": 11.5},  # collected since
        {"time": at(hours=50), "frp": 3.0},
        **(place | {"platform": "NOAA-20"}),
    )
    fire, power = feeds("fire", "thermal_power")
    assert short(fire, "value", "label") == [
        (50, 3, "NOAA-20 VIIRS · nominal confidence"),
        (6, 1, "NOAA-20 VIIRS · nominal confidence"),
        (3, 7, "NOAA-20 VIIRS · nominal confidence"),
        (2, 8, "NOAA-20 VIIRS · high confidence"),
    ]
    # More may arrive for the hour of the newest detection of each satellite.
    assert short(power, "platform", "value") == [
        (6, "NOAA-20", 1),
        (3, "NOAA-20", 7),
        (2, "NOAA-20", 8),
    ]


def test_one_goes_supplies_the_whole_week():
    def minutes(start, count, satellite, flux):
        put(
            "noaa_swpc/xrs",
            *(
                {"time": start + timedelta(minutes=i), "flux": flux + i * 1e-8}
                for i in range(count)
            ),
            platform=satellite,
            observed_flux=flux,
            band="0.1-0.8nm",
            electron_correction=0.0,
            electron_contaminated=False,
        )

    minutes(at(hours=2), 60, 19, 1e-6)
    minutes(at(hours=2), 30, 18, 5e-6)
    doc = feeds("space_weather")
    assert short(doc, "value", "label") == [
        (1.767, 1.14, "GOES-19 XRS"),
        (1.517, 1.29, "GOES-19 XRS"),
        (1.267, 1.44, "GOES-19 XRS"),
        (1.017, 1.59, "GOES-19 XRS"),
    ]
    # Older samples of the other satellite make it the one with the better cover.
    times = [{"time": at(hours=h)} for h in range(50, 60)]
    put("noaa_swpc/xrs_15m", *times, platform="GOES-18", flux=2e-6)
    doc = feeds("space_weather")
    assert {row["platform"] for row in doc["records"]} == {"GOES-18"}
    assert len(doc["records"]) == 12


def test_a_quarter_collected_in_part_keeps_the_higher_peak():
    minute = {"platform": 19, "band": "0.1-0.8nm", "electron_contaminated": False}
    put(
        "noaa_swpc/xrs",
        *({"time": at(minutes=m), "flux": 1e-6} for m in range(1, 183)),
        **minute,
    )
    peaks = [(230, 5e-6), (205, 6e-6), (184, 7e-6), (40, 1e-6)]
    times = [{"time": at(minutes=m), "flux": flux} for m, flux in peaks]
    put("noaa_swpc/xrs_15m", *times, platform="GOES-19")
    rows = short(feeds("space_weather"), "value")
    # The quarters before the first collected minute, and the one that it is part of.
    assert rows[:4] == [(3.833, 5), (3.417, 6), (3.067, 7), (3, 1)]
    assert len(rows) == 3 + 12


def test_earthquakes_and_solar_wind():
    put(
        "usgs_quakes/events",
        {"id": "a", "time": END, "magnitude": 2.5, "label": "Sea", "depth": None},
        {"id": "b", "time": START, "magnitude": 6.0, "depth": 3.0},
        {"id": "c", "time": at(hours=1), "magnitude": 3.0, "depth": 3.0},
        lat=1.0,
        lon=2.0,
        elevation=1.0,
        updated=END,
        url="https://earthquake.usgs.gov/a",
        stations=1,
        gap=1.0,
        rms=1.0,
    )
    quakes = feeds("earthquake")
    assert short(quakes, "label", "depth_km") == [(1, "c", 3), (0, "Sea", None)]
    put(
        "noaa_rtsw/wind",
        {"time": at(hours=2), "platform": "SOLAR1", "active": True, "speed": 400.0},
        {"time": at(hours=1), "platform": "SOLAR1", "active": True, "speed": None},
        {"time": at(hours=2), "platform": "ACE", "active": False, "speed": 500.0},
    )
    wind = feeds("solar_wind")
    assert short(wind, "platform", "value") == [(2, "SOLAR-1", 400)]
    # No catalog holds this craft, so no body is claimed.
    assert "body" not in wind["records"][0]
    with pytest.raises(weekly.NoData, match="never collected"):
        feeds("protons")


def fill(quakes=(1,)):
    """The least a publication needs."""
    track(60133)
    same = {"lat": 1.0, "lon": 2.0, "elevation": 1.0}
    put("earthscope_iu/stations", {"station": "ADK", "time": at(days=99)}, **same)
    report = {"station": "KJFK", "temperature": 1.0}
    hours = [{"time": at(hours=h)} for h in (1, 150)]
    put("iem_metar/reports", *hours, **(report | same))
    flashes("noaa_glm/flashes", at(hours=3), 5)
    granules(at(hours=3), 1)
    facts = {"platform": "N20", "confidence": "high", "frp": 1.0}
    put("nasa_firms/detections", *hours, **(facts | same))
    put("noaa_swpc/xrs", *hours, platform=19, flux=1e-6, electron_contaminated=False)
    put(
        "usgs_quakes/events",
        *({"id": str(h), "time": at(hours=h)} for h in quakes),
        **(same | {"magnitude": 3.0, "depth": 1.0, "updated": END}),
    )


@pytest.fixture
def now(monkeypatch):
    """Let the clock of the publisher stand still at some hour."""
    real = jobs.cutoff

    def move(moment):
        monkeypatch.setattr(
            jobs, "cutoff", lambda value=None: real(moment if value is None else value)
        )

    move(END)
    return move


def test_one_part_that_fails_does_not_stop_the_others(tmp_path, monkeypatch, caplog):
    fill()

    def broken(*args):
        raise KeyError("kp")

    monkeypatch.setattr(weekly_events, "solar_events", broken)
    monkeypatch.setattr(weekly_health, "operations", lambda *args: None)
    monkeypatch.setattr(weekly, "OBSERVATIONS", (*weekly.OBSERVATIONS, "unknown"))
    missing = weekly.build(lake.Lake(), END, tmp_path, load_registry())
    assert missing["solar_events"] == "KeyError: 'kp'"
    assert missing["operations"] == "nothing was collected"
    assert "no entry 'unknown'" in missing["samples/unknown"]
    assert "orbits/NOAA-20" in missing
    assert "solar_events is left out" in caplog.text
    assert jobs.validate_window(tmp_path, END) == END
    written = {path.stem for path in tmp_path.glob("samples/*.json")}
    assert STUDIES.keys() <= written and "protons" not in written


def test_a_bad_row_costs_only_itself(tmp_path, monkeypatch, now):
    fill()
    time = weekly._iso(at(hours=1))
    good = {"body": "60133", "time": time, "metric": "Height", "value": 1, "unit": "km"}
    faults = [good | {"metric": "Mass", "unit": ""}, good, good | {"body": "1"}]
    doc = {"source_url": "https://example.gov/", "records": [good, *faults]}
    monkeypatch.setattr(weekly_health, "operations", lambda *args: doc)
    sites = weekly_events.volcanoes(lake.Lake(), START, END)
    notice = {"volcano": "kilauea", "time": time, "title": "A", "url": "https://a.gov/"}
    sites["end"] = weekly._iso(END)
    sites["reports"] = [notice, notice | {"url": "http://a.gov/b"}, notice]
    monkeypatch.setattr(weekly_events, "volcanoes", lambda *args: sites)
    sun = weekly_events.solar_events(lake.Lake(), START, END)
    sun["forecast"] = {"issued": time, "kp_issued": time}
    sun["forecast"]["days"] = [
        {"date": "2026-12-17", "c": None, "m": 1, "x": 1, "proton": 1, "kp": 9.33}
    ]
    monkeypatch.setattr(weekly_events, "solar_events", lambda *args: sun)

    result = jobs.publish_week()
    missing = result["missing"]
    assert missing["operations/records"].startswith("3 of 4 rows were refused: expect")
    assert missing["volcanoes/reports"].startswith("2 of 3 rows")
    assert "kp" in missing["solar_events/forecast"]
    atlas = Atlas()
    assert atlas.operations().sizes["obs"] == 1
    assert atlas.volcano_reports().sizes["report"] == 1
    assert atlas.solar()["forecast"].sizes["day"] == 0


def test_a_feed_that_is_bad_throughout_is_left_out(tmp_path, monkeypatch, now):
    fill()
    row = {"body": "60133", "time": weekly._iso(END), "value": 1, "unit": ""}
    rows = [row | {"metric": str(i)} for i in range(500)]
    doc = {"source_url": "https://example.gov/", "records": rows}
    monkeypatch.setattr(weekly_health, "operations", lambda *args: doc)
    missing = jobs.publish_week()["missing"]
    assert "more than 20 rows are refused" in missing["operations"]
    assert Atlas().operations() is None


def test_silences_are_named():
    hours = [*range(160, 100, -3), *range(60, 20, -3)]
    time = np.array([weekly._moment(at(hours=h)) for h in hours])
    note = weekly._gap(time, START)
    assert "begin on 9 December 2026 at 20:00 UTC" in note
    assert "no readings from 12 December 2026 at 05:00 UTC to 14 December" in note
    assert "readings end on 15 December 2026 at 15:00 UTC" in note
    whole = np.array([weekly._moment(at(hours=h)) for h in range(168, 0, -3)])
    assert weekly._gap(whole, START) == ""


def test_operations_hear_only_of_bodies_in_the_batch(tmp_path, monkeypatch):
    fill()
    heard = []
    monkeypatch.setattr(weekly_health, "operations", lambda *args: heard.extend(args))
    weekly.build(lake.Lake(), END, tmp_path, load_registry())
    fleet, ground = heard[3:]
    assert list(fleet) == ["60133"]
    assert ground == {"IU.ADK", "KJFK"}


def test_a_week_is_published_once_and_an_older_one_beside_it(now):
    fill()
    rehearsal = jobs.publish_week(dry_run=True)
    assert rehearsal["dry_run"] and not jobs._path().exists()
    first = jobs.publish_week()
    assert first["changed"] and first["branch"] == "main"
    assert jobs.publish_week() == first | {"changed": False}
    atlas = Atlas()
    assert atlas.storms() is None
    assert all(p["kind"] != "storms" for p in atlas.products())
    pins = atlas.publication["source_snapshots"]
    assert pins == first["source_snapshots"] == rehearsal["source_snapshots"]
    assert {"celestrak_gp", "iem_metar", "usgs_quakes"} <= pins.keys()
    assert atlas.study("weather").sizes["obs"] == 2
    assert atlas.study("fire").body.values.tolist() == ["43013"] * 2
    assert {b["id"] for b in atlas.bodies()} == {"60133", "IU.ADK", "KJFK"}

    # An hour later the same week is a past one.
    now(END + timedelta(hours=1))
    put(
        "usgs_quakes/events",
        {"id": "late", "time": at(hours=9), "magnitude": 4.0, "updated": END},
        lat=1.0,
        lon=2.0,
        elevation=1.0,
        depth=1.0,
    )
    past = jobs.publish_week(END)
    assert past["source_snapshots"]["usgs_quakes"] != pins["usgs_quakes"]
    assert lake.Lake(pins=pins).info("usgs_quakes/events").rows == 1
    assert past["branch"] == "week-2026-12-16T12Z"
    repo = repository()
    assert repo.lookup_branch("main") == first["snapshot"]
    assert repo.lookup_branch(past["branch"]) == past["snapshot"]
    assert Atlas(snapshot=past["snapshot"]).study("earthquake").sizes["obs"] == 2
    assert Atlas().study("earthquake").sizes["obs"] == 1
    with pytest.raises(ValueError, match="current hour"):
        jobs.publish_week(END + timedelta(hours=2))
    # Nothing reaches this far back, and no branch may say otherwise.
    with pytest.raises(ValueError, match="orbits"):
        jobs.publish_week(END - timedelta(days=30))
    assert repository().list_branches() == {"main", past["branch"]}


def test_a_failed_first_publication_leaves_no_branch(now, monkeypatch):
    fill()
    jobs.publish_week()
    now(END + timedelta(hours=1))

    def refuse(*args, **kwargs):
        raise ValueError("damaged")

    monkeypatch.setattr(jobs, "ingest", refuse)
    with pytest.raises(ValueError, match="damaged"):
        jobs.publish_week(END)
    assert repository().list_branches() == {"main"}


def test_a_page_keeps_its_snapshot_for_two_days_after_it_was_replaced(now, monkeypatch):
    fill()
    report = {"time": END, "temperature": 1.0, "lat": 1.0, "lon": 2.0}
    snapshots = []
    for station in ("KDEN", "KSEA", "KORD"):
        put("iem_metar/reports", report | {"station": station})
        snapshots.append(jobs.publish_week()["snapshot"])
    repo = repository()
    written = {s.id: s.written_at for s in repo.ancestry(branch="main")}
    # The limit falls into the time in which the second one was the newest.
    middle = written[snapshots[1]] + (written[snapshots[2]] - written[snapshots[1]]) / 2
    monkeypatch.setattr(jobs, "KEEP_SNAPSHOTS", datetime.now(UTC) - middle)
    jobs._thin(repo)
    kept = {s.id for s in repository().ancestry(branch="main")}
    assert snapshots[0] not in kept and set(snapshots[1:]) <= kept
    assert Atlas(snapshot=snapshots[1]).study("weather").sizes["obs"] == 4


def test_a_page_opened_during_the_first_publication_waits_for_it(now):
    fill()
    opened = []
    with jobs.local_writer() as repo:
        page = threading.Thread(target=lambda: opened.append(Atlas().snapshot))
        page.start()
        page.join(0.5)
        assert page.is_alive(), "it would fill the store with the bundled week"
        folder = store.SAMPLES
        snapshot = store.ingest(repo, folder, registry=load_registry())
    page.join(10)
    assert opened == [snapshot]


def test_old_publications_are_forgotten_but_not_the_newest(now, monkeypatch):
    fill()
    now(END + timedelta(hours=1))
    past = jobs.publish_week(END)["snapshot"]
    now(END)
    old = jobs.publish_week()["snapshot"]
    repository().create_tag("keep", old)
    report = {"time": END, "temperature": 1.0, "lat": 1.0, "lon": 2.0}
    put("iem_metar/reports", report | {"station": "KDEN"})
    middle = jobs.publish_week()["snapshot"]
    monkeypatch.setattr(jobs, "KEEP_SNAPSHOTS", timedelta(0))
    monkeypatch.setattr(jobs, "KEEP_OVERWRITTEN", timedelta(minutes=-1))
    put("iem_metar/reports", report | {"station": "KSEA"})
    newest = jobs.publish_week()["snapshot"]
    repo = repository()
    kept = {info.id for info in repo.ancestry(branch="main")}
    assert newest in kept and middle not in kept
    for snapshot, stations in ((past, 1), (old, 1), (newest, 3)):
        assert len(set(Atlas(repo, snapshot).study("weather").body.values)) == stations
    # A store with one snapshot left is not taken for an empty one.
    assert Atlas(repo).snapshot == newest
    assert not list(jobs._path().glob("overwritten/*"))


def test_a_batch_needs_the_first_feed_of_every_notebook(tmp_path, now):
    fill(quakes=())
    with pytest.raises(ValueError, match="samples/earthquake: no reading"):
        jobs.publish_week()


def test_a_reading_is_a_number_or_a_word():
    stations = {"stations": [], "systems": []}
    fleet = {"satellites": [{"id": "60133", "instruments": ["GLM"]}]}
    payloads = {"stations": json.dumps(stations), "orbits": json.dumps(fleet)}
    row = {"body": "60133", "metric": "Status", "time": "2026-12-16T12:00:00Z"}

    def read(*rows):
        doc = {"source_url": "https://example.gov/", "records": [dict(r) for r in rows]}
        return store._operations(doc, payloads)

    word = row | {"text": "Operational"}
    number = row | {"metric": "Current", "value": 2, "unit": "A"}
    data = read(word, number)
    assert data.text.values.tolist() == ["Operational", ""]
    assert np.isnan(data.value.values[0]) and data.value.values[1] == 2
    for bad in (row, word | {"value": 2, "unit": "A"}, word | {"text": " "}):
        with pytest.raises(ValueError):
            read(bad)
    with pytest.raises(ValueError, match="unit"):
        read(row | {"value": 2})

    from constellation_insights.science.domain import _latest

    class Pinned:
        def operations(self):
            return data

    (latest,) = _latest(Pinned()).values()
    assert latest[0]["text"] == "Operational" and latest[0]["value"] is None
    assert latest[1]["value"] == 2 and "text" not in latest[1]
    json.dumps(latest, allow_nan=False)


def wait(condition):
    done = threading.Event()
    for _ in range(500):
        if condition():
            return True
        done.wait(0.02)
    return False


def test_the_loop_publishes_once_an_hour_and_survives_a_failure(
    feed,
    monkeypatch,
    caplog,
):
    monkeypatch.setattr(pipeline, "TICK", 0.02)
    plain("demo", every="1s")
    calls, lines = [], CSV.splitlines()

    def answer(handler):
        """One more reading each time, so that every run stores something."""
        lines.append(f"2026-12-16T12:{len(lines):02}:00Z,G19,1")
        return 200, "\n".join(lines).encode()

    def publish():
        calls.append(len(lines))
        if len(calls) == 1:
            raise RuntimeError("no space left")
        return {"snapshot": "A"}

    feed.answers["feed.example.gov/demo.csv"] = answer
    # The test may begin just before a full hour.
    monkeypatch.setattr(pipeline, "HOUR", timedelta(days=1))
    stop = threading.Event()
    loop = threading.Thread(target=pipeline.loop, args=(stop, publish))
    loop.start()
    assert wait(lambda: len(calls) == 2), "a failure is tried again"
    held = len(lines)
    assert wait(lambda: len(lines) >= held + 2), "the collection goes on"
    stop.set()
    loop.join(10)
    assert len(calls) == 2
    assert "no space left" in caplog.text


def test_the_command_publishes_after_collecting_once(monkeypatch, capsys):
    ended, weeks = [], []
    monkeypatch.setattr(pipeline, "run_due", lambda stop, source: ended.append(1) or [])

    def publish(end=None, *, dry_run=False):
        assert ended or end, "the collection comes first"
        weeks.append((end, dry_run))
        return {"snapshot": "A"}

    monkeypatch.setattr(jobs, "publish_week", publish)

    def command(*words):
        monkeypatch.setattr(sys, "argv", ["constellation-insights", *words])
        cli.main()

    command("pipeline", "run", "--once", "--no-publish")
    assert not weeks
    command("pipeline", "run", "--once")
    assert weeks == [(None, False)]
    capsys.readouterr()
    command("publish", "--end", "2026-12-16T12:00", "--dry-run")
    assert weeks[1:] == [(END, True)]
    assert json.loads(capsys.readouterr().out) == {"snapshot": "A"}
    monkeypatch.setattr(jobs, "publish_week", lambda: 1 / 0)
    with pytest.raises(SystemExit):
        command("pipeline", "run", "--once")
