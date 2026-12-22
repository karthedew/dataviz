"""The weekly event documents, from a small lake and through the validators of the store.

The earthquake payload was recorded on 17 December 2026 and cut to six events.
"""

import json
import shutil
from datetime import UTC, datetime, timedelta
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import numpy as np
import pytest
from test_fetch import Feed

from constellation_insights.collection import fetch, pipeline
from constellation_insights.config.declare import load
from constellation_insights.publishing import weekly_events
from constellation_insights.science import solar
from constellation_insights.storage import lake, store
from constellation_insights.storage.contract import build
from constellation_insights.storage.lake import Lake

REPO = Path(__file__).parents[1]
WEEK = REPO / "tests/payloads/tables/usgs_quakes_all/week.geojson"
ADDRESS = "earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_week.geojson"
END = datetime(2026, 12, 17, 15, tzinfo=UTC)
START = END - timedelta(days=7)
KILAUEA = (19.421, -155.287)


@pytest.fixture(scope="module")
def datasets():
    return load(REPO)[0].datasets


@pytest.fixture
def put(monkeypatch, tmp_path, datasets):
    """Store rows under their real declaration."""
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_LAKE", str(tmp_path / "lake"))

    def put(id, rows):
        columns = {name: np.array([row[name] for row in rows]) for name in rows[0]}
        stored, rejects = build(datasets[id], columns)
        assert rejects == []
        owner, name = id.split("/")
        lake.write(owner, {name: stored}, {name: datasets[id]}, meta={})

    return put


# The source of small earthquakes


@pytest.fixture
def feed(monkeypatch, tmp_path):
    root = tmp_path / "root"
    shutil.copytree(REPO / "constellations", root / "constellations")
    (root / "sources").symlink_to(REPO / "sources")
    feed = Feed()
    feed.answers[ADDRESS] = (200, WEEK.read_bytes())
    monkeypatch.setattr(fetch, "HTTPSConnection", feed.connect)
    monkeypatch.setattr(pipeline, "ROOT", root)
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_LAKE", str(tmp_path / "lake"))
    yield feed
    feed.close()


def collect():
    result = pipeline.run_once("usgs_quakes_all", now=END)
    assert (result.state, result.error) == ("ok", None)
    return result


def test_earthquakes_of_every_size_are_stored_once(feed):
    first = collect()
    assert (first.added, first.excluded, first.quarantined) == (4, 2, 0)
    rows = Lake().read("usgs_quakes_all/events")
    assert rows.magnitude.min() < 0
    np.testing.assert_allclose(rows.elevation, -1000 * rows.depth)
    assert collect().added == 0


def test_an_event_the_usgs_renames_is_not_kept_twice(feed):
    collect()
    before = set(Lake().read("usgs_quakes_all/events").id.values.tolist())
    page = json.loads(WEEK.read_text())
    quakes = [f for f in page["features"] if f["id"] in before]
    quakes.sort(key=lambda f: f["properties"]["time"])
    renamed, blast = quakes[-1]["id"], quakes[-2]["id"]
    quakes[-1]["id"] = "us7000test"
    quakes[-2]["properties"]["type"] = "quarry blast"
    feed.answers[ADDRESS] = (200, json.dumps(page).encode())
    assert collect().removed == 2
    after = set(Lake().read("usgs_quakes_all/events").id.values.tolist())
    assert after == before - {renamed, blast} | {"us7000test"}


# Solar events


def flare(peak, platform="GOES-18", event="10", **more):
    time = np.datetime64(peak)
    return {
        "time": time - np.timedelta64(5, "m"),
        "end": time + np.timedelta64(5, "m"),
        "peak": time,
        "platform": platform,
        "hg_lat": np.nan,
        "hg_lon": np.nan,
        "event": event,
        "flare_class": "C1.0",
        "peak_flux": 1e-6,
        "fluence": np.nan,
        "region": "",
        "position_source": "",
        "preferred": True,
        **more,
    }


def region(time, number="4588", lat=-11, lon=19, area=np.nan):
    return {
        "time": np.datetime64(time),
        "platform": "NOAA SWPC",
        "hg_lat": lat,
        "hg_lon": lon,
        "region": number,
        "area": area,
        "spots": np.nan,
        "magnetic": "",
        "spot_class": "",
        **dict.fromkeys(("c_flares", "m_flares", "x_flares"), 0),
    }


def issue(time, product, day, **values):
    blank = dict.fromkeys(("class_m", "class_x", "proton", "kp"), np.nan)
    return {
        "time": np.datetime64(time),
        "platform": "NOAA SWPC",
        "product": product,
        "day": np.datetime64(day, "us"),
        **blank,
        **values,
    }


def solar_events():
    doc = weekly_events.solar_events(Lake(), START, END)
    solar.payloads(doc)
    return doc


def test_flares_are_chosen_by_peak_and_counted_once(put):
    put(
        "noaa_swpc/flares",
        [
            # Began before the week and peaked in it.
            flare("2026-12-10T15:00"),
            flare("2026-12-10T14:59", event="9"),
            flare("2026-12-17T15:00", event="30"),
            flare("2026-12-17T14:58", event="20"),
            flare("2026-12-12T00:00", event="15", preferred=False),
            # One event and peak, reported with two regions.
            flare("2026-12-13T00:00", "GOES-19", event="17", flare_class="C2.0"),
            flare("2026-12-13T00:00", "GOES-18", event="17", region="4590"),
        ],
    )
    events = solar_events()["events"]
    assert [event["id"] for event in events] == [
        "20261210T150000-10",
        "20261213T000000-17",
        "20261217T145800-20",
    ]
    assert events[0]["start"] == "2026-12-10T14:55:00Z"
    assert events[1]["observatory"] == "G18" and events[1]["region"] == "4590"
    assert events[2]["end"] is None, "it ended after the week did"


def stopped(tmp_path, source, time):
    """The pipeline last read this source at `time`."""
    state = {"sources": {source: {"last_success": time}}}
    (tmp_path / "lake/status.json").write_text(json.dumps(state))


def test_days_that_were_not_read_are_not_quiet(put, tmp_path):
    put("noaa_swpc/flares", [flare("2026-12-12T00:00")])
    put("usgs_hans/notices", [notice("2026-12-12T12:00", "332010", "Kilauea", "WATCH")])
    stopped(tmp_path, "noaa_swpc", "2026-12-17T14:45:00+00:00")
    assert solar_events()["end"] == "2026-12-17T15:00:00Z"
    stopped(tmp_path, "noaa_swpc", "2026-12-14T09:30:07.5+00:00")
    doc = solar_events()
    assert doc["end"] == "2026-12-14T09:30:07Z" and len(doc["events"]) == 1
    assert "last read on 14 December 2026 at 09:30 UTC" in doc["description"]
    assert volcanoes()["end"] == "2026-12-17T15:00:00Z"
    stopped(tmp_path, "usgs_hans", "2026-12-14T09:30:00+00:00")
    doc = volcanoes()
    assert doc["end"] == "2026-12-14T09:30:00Z" and doc["reports"]
    assert "last read on 14 December" in doc["description"]


def test_a_week_that_was_never_read_has_no_quiet_day(put, tmp_path):
    put("noaa_swpc/flares", [flare("2026-11-30T00:00")])
    stopped(tmp_path, "noaa_swpc", "2026-12-01T00:00:00+00:00")
    assert solar_events()["end"] == "2026-12-10T15:00:01Z"


def test_a_stand_in_position_comes_from_a_region_in_the_document(put):
    put(
        "noaa_swpc/regions",
        [
            region("2026-12-10T00:00", lon=6),  # before the week
            region("2026-12-11T00:00", lon=19, area=130),
            region("2026-12-12T00:00", lon=33),
        ],
    )
    stand_in = {"region": "4588", "position_source": "region", "hg_lat": -11}
    own = {"position_source": "event", "hg_lat": 5, "hg_lon": -60}
    put(
        "noaa_swpc/flares",
        [
            # The lake placed it with the region of the 10th.
            flare("2026-12-10T15:05", hg_lon=6, event="1", **stand_in),
            flare("2026-12-14T00:00", hg_lon=33, event="2", **stand_in),
            flare("2026-12-11T20:00", region="4588", event="3", **own),
        ],
    )
    doc = solar_events()
    assert [r["location"] for r in doc["regions"]] == ["S11W19", "S11W33"]
    assert (doc["regions"][0]["area"], doc["regions"][1]["area"]) == (130, None)
    first, third, second = doc["events"]
    assert (first["location"], first["region_time"]) == (
        "S11W19",
        "2026-12-11T00:00:00Z",
    )
    assert (second["position_source"], second["lat"]) == (None, None)
    assert (third["location"], third["position_source"]) == ("N05E60", "event")
    assert third["region_time"] == "2026-12-12T00:00:00Z"


def test_the_forecast_is_the_newest_issue_of_each_bulletin(put):
    chances, kp = "3-day predictions", "3-day forecast"
    put(
        "noaa_swpc/forecast",
        [
            issue("2026-12-15T22:00", chances, "2026-12-16", class_m=90),
            issue("2026-12-16T22:00", chances, "2026-12-17", class_m=5, class_x=1),
            issue("2026-12-16T22:00", chances, "2026-12-18", class_m=10),
            issue("2026-12-17T12:30", kp, "2026-12-17", kp=3.67),
            issue("2026-12-17T15:30", kp, "2026-12-17", kp=8),  # after the end
        ],
    )
    forecast = solar_events()["forecast"]
    assert forecast["issued"] == "2026-12-16T22:00:00Z"
    assert forecast["kp_issued"] == "2026-12-17T12:30:00Z"
    assert [(d["date"], d["m"], d["x"], d["kp"]) for d in forecast["days"]] == [
        ("2026-12-17", 5, 1, 3.67),
        ("2026-12-18", 10, None, None),
    ]


def test_kp_week_uses_only_completed_intervals_and_bulletins_as_of_cutoff(put):
    put(
        "noaa_kp/observations",
        [
            {
                "platform": "NOAA SWPC",
                "time": f"2026-12-17T{hour}:00",
                "kp": kp,
                "stations": 8,
            }
            for hour, kp in [("12", 0), ("15", 6)]
        ],
    )
    put(
        "noaa_kp/outlook",
        [
            {
                "platform": "NOAA SWPC",
                "time": issued,
                "day": f"2026-12-{day}T00:00",
                "kp": kp,
            }
            for issued, day, kp in [
                ("2026-12-14T02:30", 17, 5),
                ("2026-12-14T02:30", 18, 2),
                ("2026-12-14T02:30", 28, 6),
                ("2026-12-18T02:30", 18, 8),
            ]
        ],
    )
    put(
        "noaa_swpc/forecast",
        [issue("2026-12-17T12:30", "3-day forecast", "2026-12-17", kp=3.67)],
    )
    put(
        "noaa_swpc/kp_3h",
        [
            {
                "time": f"2026-12-17T{hour}:30",
                "platform": "NOAA SWPC",
                "valid": "2026-12-17T18:00",
                "kp": kp,
            }
            for hour, kp in [("00", 8), ("12", 3.67), ("16", 9)]
        ],
    )
    data = solar.payloads(solar_events())
    assert [r["kp"] for r in json.loads(data["solar/kp"])["rows"]] == [0]
    week = json.loads(data["solar/kp_forecast"])["rows"]
    assert [d["kp"] for d in week] == [3.67, 2, None, None, None, None, None]
    assert week[1]["issued"] == "2026-12-14T02:30:00Z"
    model = solar.kp_model(
        {
            path.split("/")[1]: solar.dataset(path, json.loads(payload))
            for path, payload in data.items()
        }
    )
    assert model["intervals"] == [{"time": "2026-12-17T18:00:00Z", "kp": 3.67}]
    assert [row["kp"] for row in model["outlook"]] == [5, 2, 6]


# Volcanoes


def notice(time, vnum, volcano, alert, **more):
    return {
        "time": np.datetime64(time),
        "lat": 20.4,
        "lon": 145.0,
        "elevation": -55,
        "notice": f"N-{time}",
        "vnum": vnum,
        "volcano": volcano,
        "observatory": "NMI",
        "type": "Weekly Update",
        "scope": "site",
        "alert": alert,
        "color": "",
        "title": "",
        "summary": "A summary.",
        "url": f"https://volcanoes.usgs.gov/hans-public/notice/N-{time}",
        **more,
    }


def volcanoes():
    doc = weekly_events.volcanoes(Lake(), START, END)
    store.volcano_reports(doc)
    return doc


def test_volcanoes_on_alert_join_the_seven(put):
    day = "2026-12-1{}T12:00".format
    put(
        "usgs_hans/notices",
        [
            notice(day(1), "284141", "Ahyi Seamount", "ADVISORY"),
            # One notice for several volcanoes. A mention without a level.
            notice(day(2), "284141", "Ahyi Seamount", "", scope="regional"),
            notice(day(2), "284160", "Agrigan", "", scope="regional"),
            notice(day(2), "311110", "Kanaga", "WATCH"),
            notice(day(3), "311110", "Kanaga", "NORMAL"),
            notice("2026-12-09T12:00", "311320", "Akutan", "WATCH"),
            notice(day(4), "332010", "Kilauea", "WATCH", type="VAN/VONA"),
            notice("2026-12-17T15:00", "332010", "Kilauea", "WATCH"),
            notice(day(5), "", "", "", scope="observatory"),
        ],
    )
    doc = volcanoes()
    saved = json.loads((REPO / "data/volcanoes.json").read_text())
    assert doc["volcanoes"][:7] == saved["volcanoes"]
    (added,) = doc["volcanoes"][7:]
    assert (added["id"], added["name"], added["elevation_m"]) == (
        "ahyi-seamount",
        "Ahyi Seamount",
        -55,
    )
    assert [(r["volcano"], r["alert"]) for r in doc["reports"]] == [
        ("ahyi-seamount", "ADVISORY"),
        ("ahyi-seamount", None),
        ("kilauea", "WATCH"),
    ]
    assert doc["reports"][-1]["title"] == "NMI · Volcano Activity Notice"


def test_a_reviewed_headline_stays_with_its_notice(put):
    saved = json.loads((REPO / "data/volcanoes.json").read_text())["reports"][-1]
    put(
        "usgs_hans/notices",
        [
            notice(
                saved["time"].removesuffix("Z"),
                "332020",
                "Mauna Loa",
                "",
                notice=saved["notice_id"],
            )
        ],
    )
    (report,) = volcanoes()["reports"]
    assert (report["title"], report["reviewed"]) == (saved["title"], True)


# Heat and earthquakes near the volcanoes


def pixel(time, lat=KILAUEA[0], lon=KILAUEA[1], **more):
    return {
        "time": np.datetime64(time),
        "lat": lat,
        "lon": lon,
        "platform": "NOAA-20",
        "frp": 5.0,
        "confidence": "nominal",
        **more,
    }


def detection(*args, **more):
    blank = {"daynight": "day", "scan": 0.4, "track": 0.4, "version": "2"}
    return {**pixel(*args, **more), **blank}


def quake(id, time, magnitude, lat=KILAUEA[0]):
    return {
        "id": id,
        "time": np.datetime64(time),
        "updated": np.datetime64(time),
        "lat": lat,
        "lon": KILAUEA[1],
        "elevation": -2000,
        "depth": 2,
        "magnitude": magnitude,
        **dict.fromkeys(("magnitude_type", "network", "status"), ""),
        "label": "Near the summit",
        **dict.fromkeys(("stations", "gap", "rms"), np.nan),
        "url": f"https://earthquake.usgs.gov/earthquakes/eventpage/{id}",
    }


def volcano_events():
    catalog = weekly_events.volcanoes(Lake(), START, END)
    doc = weekly_events.volcano_events(Lake(), START, END, catalog)
    for layer in (doc["fire"], doc["earthquake"]):
        if layer["records"]:
            store.observations(layer)
    return doc


def hours(first, last):
    """Every second hour, as often as a feed at work has rows from somewhere."""
    return np.arange(np.datetime64(first), np.datetime64(last), np.timedelta64(2, "h"))


def test_gaps_in_the_heat_are_filled_from_the_import_without_overlap(put):
    watched = [*hours("2026-12-13T01", "2026-12-14T02")]
    watched += [*hours("2026-12-16T00", "2026-12-17T14")]
    put(
        "nasa_firms/detections",
        [
            *(detection(time, lat=-30) for time in watched),
            detection("2026-12-16T11:00"),
            detection("2026-12-16T12:30", lat=KILAUEA[0] + 0.44),
            detection("2026-12-16T12:30", lat=KILAUEA[0] + 0.6),
            detection("2026-12-16T13:00", platform="NOAA-21"),
            detection("2026-12-16T14:00", frp=0),
            detection("2026-12-16T15:00", confidence="high"),
        ],
    )
    put(
        "nasa_firms/summit_pixels",
        [
            pixel("2026-12-10T12:00"),  # before the week
            pixel("2026-12-12T11:00"),
            pixel("2026-12-13T11:30"),  # the feed was at work and has no such pixel
            pixel("2026-12-15T11:00"),
            pixel("2026-12-16T11:00"),
        ],
    )
    fire = volcano_events()["fire"]
    assert [r["time"][:16] for r in fire["records"]] == [
        "2026-12-12T11:00",
        "2026-12-15T11:00",
        "2026-12-16T11:00",
        # Mauna Loa is within 50 km too, and one pixel is still one pixel.
        "2026-12-16T12:30",
        "2026-12-16T15:00",
    ]
    assert fire["records"][-1]["label"] == "NOAA-20 VIIRS · high confidence"
    assert fire["description"].count("holds only pixels near seven") == 2
    assert "to 16 December 2026 at 00:00 UTC" in fire["description"]
    assert "no data" not in fire["description"]


def test_larger_earthquakes_stand_in_for_missing_small_ones(put):
    put(
        "usgs_quakes/events",
        [
            quake("a", "2026-12-11T00:00", 3.0),
            quake("b", "2026-12-15T01:00", 2.6),
        ],
    )
    only_large = volcano_events()["earthquake"]
    assert [r["value"] for r in only_large["records"]] == [3.0, 2.6]
    assert "only earthquakes of magnitude 2.5 or above" in only_large["description"]
    put(
        "usgs_quakes_all/events",
        [
            *(
                quake(f"far{i}", time, 1.0, lat=-20)
                for i, time in enumerate(hours("2026-12-15T00", "2026-12-17T14"))
            ),
            quake("b", "2026-12-15T01:00", 2.7),
            quake("c", "2026-12-15T02:30", -0.4),
            quake("e", "2026-12-15T03:00", np.nan),
        ],
    )
    both = volcano_events()["earthquake"]
    assert [r["value"] for r in both["records"]] == [3.0, 2.7, -0.4]
    assert both["records"][0]["depth_km"] == 2
    assert both["description"].endswith("to 15 December 2026 at 00:00 UTC.")


# Storms


def files(put, platform, first, count):
    """The ledger of `count` files of 20 seconds."""
    start = np.datetime64(first, "us")
    put(
        "noaa_glm/granules",
        [
            {
                "time": start + i * np.timedelta64(20, "s"),
                "end": start + (i + 1) * np.timedelta64(20, "s"),
                "created": start + (i + 1) * np.timedelta64(20, "s"),
                "received": start + (i + 1) * np.timedelta64(20, "s"),
                "platform": platform,
                "instrument": "GLM",
                "product": "GLM-L2-LCFA",
                "object": f"{platform}/{first}/{i}",
                "bytes": 1,
                "latency_s": 20.0,
                "flashes": 1,
            }
            for i in range(count)
        ],
    )


def lightning(put, platform, first, lat, lon, count, seconds=600, width=0.1, **more):
    start = np.datetime64(first, "us")
    put(
        "noaa_glm/flashes",
        [
            {
                "time": start + np.timedelta64(i * seconds * 1000 // count, "ms"),
                "lat": lat + width * np.sin(i),
                "lon": (lon + width * np.cos(i) + 180) % 360 - 180,
                "platform": platform,
                "instrument": "GLM",
                "flash": int(abs(lat * 1e6)) + i,
                "energy": 1e-13,
                "area": 1e8,
                "duration": 0.3,
                "quality": 0,
                **more,
            }
            for i in range(count)
        ],
    )


def storms():
    doc = weekly_events.storms(Lake(), START, END)
    data = store.storm_observations(doc)
    counts = {s["id"]: int((data.storm == s["id"]).sum()) for s in doc["storms"]}
    return doc, data, counts


SAVED = ["cochabamba", "chaco", "parana", "amazonas"]


def test_recent_storms_lead_and_the_saved_ones_stay(put):
    newest = "2026-12-17T14:45"
    for platform in ("GOES-18", "GOES-19"):
        files(put, platform, "2026-12-17T13:45", 60)
        files(put, platform, newest, 60)
    lightning(put, "GOES-19", "2026-12-17T13:45", -30, -60, 900)
    lightning(put, "GOES-19", newest, -12.3, -100, 200)
    lightning(put, "GOES-18", newest, -12.4, -100.1, 300)  # the same storm
    lightning(put, "GOES-19", newest, 10, -60, 150)
    lightning(put, "GOES-19", newest, 30, -60, 99)
    lightning(put, "GOES-19", newest, 40, -60, 500, quality=3)
    doc, data, counts = storms()
    assert list(counts)[2:] == SAVED
    (first, n), (second, m) = list(counts.items())[:2]
    assert (first, n) == ("20261217T1445-S124W1001", 300)
    assert (second, m) == ("20261217T1445-N100W600", 150)
    assert set(data.platform.values[data.storm.values == first]) == {"GOES-18"}
    leading = doc["storms"][0]
    assert leading["title"] == "Near 12.4° S 100.1° W"
    assert (leading["start"], leading["end"]) == (
        "2026-12-17T14:45:00Z",
        "2026-12-17T15:00:00Z",
    )
    saved = json.loads((REPO / "data/storms.json").read_text())
    assert doc["records"][: len(saved["records"])] == saved["records"]
    assert doc["storms"][2:] == saved["storms"]
    assert doc["agency"] == "NOAA GOES-18 and GOES-19"


def test_a_faulty_pixel_is_no_storm(put):
    for hour in (12, 13, 14):
        files(put, "GOES-19", f"2026-12-17T{hour}:45", 45)
        window = f"2026-12-17T{hour}:45"
        lightning(put, "GOES-19", window, 21.3, -28.7, 500, width=0.001)
    lightning(put, "GOES-19", "2026-12-17T14:45", -30, -60, 150)
    doc, _, counts = storms()
    assert list(counts)[1:] == SAVED
    assert doc["storms"][0]["title"] == "Near 30.0° S 60.0° W"
    assert "21.3° N 28.7° W (GOES-19) are left out" in doc["description"]


def test_a_window_never_spans_a_missing_file(put):
    files(put, "GOES-19", "2026-12-17T14:45", 15)
    files(put, "GOES-19", "2026-12-17T14:50:20", 29)
    lightning(put, "GOES-19", "2026-12-17T14:45", 10, -60, 400, seconds=900)
    doc, _, counts = storms()
    leading = doc["storms"][0]
    assert (leading["start"], leading["end"]) == (
        "2026-12-17T14:50:20Z",
        "2026-12-17T15:00:00Z",
    )
    assert 200 < counts[leading["id"]] < 300


def test_a_storm_across_the_date_line_is_one_storm(put):
    files(put, "GOES-18", "2026-12-17T14:45", 45)
    lightning(put, "GOES-18", "2026-12-17T14:45", -15, 179.95, 140)
    _, data, counts = storms()
    (first, n), *_ = counts.items()
    assert n == 140
    lon = data.lon.values[data.storm.values == first]
    assert (lon < 0).any() and (lon > 0).any()


def test_storms_that_do_not_fit_the_page_are_named(put, monkeypatch):
    monkeypatch.setattr(weekly_events, "MOST_ROWS", 4246 + 350)
    files(put, "GOES-19", "2026-12-17T14:45", 45)
    for lat, count in ((0, 400), (10, 200), (20, 120)):
        lightning(put, "GOES-19", "2026-12-17T14:45", lat, -60, count)
    doc, data, counts = storms()
    assert list(counts.values())[:2] == [200, 120]
    assert data.sizes["obs"] <= 4246 + 350
    assert "1 of the strongest did not fit" in doc["description"]


def test_the_cluster_algorithm_still_runs(put):
    files(put, "GOES-19", "2026-12-17T14:45", 45)
    lightning(put, "GOES-19", "2026-12-17T14:45", 10, -60, 200)
    _, data, _ = storms()
    path = REPO / "algorithms/storm_detection/compute.py"
    spec = spec_from_file_location("storm_detection", path)
    algorithm = module_from_spec(spec)
    spec.loader.exec_module(algorithm)
    result = algorithm.compute(
        {"flashes": data}, {"radius_km": 25, "max_gap_seconds": 120, "min_flashes": 100}
    )
    regions = {cluster["source_region"] for cluster in result.attrs["storms"]}
    assert regions >= {"20261217T1445-N100W600", "cochabamba"}


# An empty lake


def test_nothing_collected_is_said_and_not_invented(monkeypatch, tmp_path):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_LAKE", str(tmp_path))
    sun = solar_events()
    assert (sun["events"], sun["regions"], sun["forecast"]["days"]) == ([], [], [])
    assert "were not collected" in sun["description"]
    ground = volcanoes()
    assert len(ground["volcanoes"]) == 7 and ground["reports"] == []
    # This is how the page knows that its reports are incomplete.
    assert ground["end"] < "2026-12-11"
    events = volcano_events()
    for layer in (events["fire"], events["earthquake"]):
        assert layer["records"] == []
        assert "It has no data from 10 December" in layer["description"]
    doc, _, counts = storms()
    assert list(counts) == SAVED
    assert "No recent flashes were collected" in doc["description"]
