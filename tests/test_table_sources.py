"""The sources that are tables or catalogs, run through the real pipeline.

The payloads were recorded on 17 December 2026 and cut to a few rows. Three rows were
written by hand: a MODIS detection of low confidence, an airport report without a
temperature and one with an impossible temperature.
"""

import json
import re
import shutil
import sys
from datetime import UTC, datetime, timedelta
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import numpy as np
import pytest
from test_fetch import Feed

from constellation_insights.collection import fetch, pipeline
from constellation_insights.config.declare import load
from constellation_insights.storage.lake import Lake

REPO = Path(__file__).parents[1]
PAYLOADS = Path(__file__).with_name("payloads") / "tables"
NOW = datetime(2026, 12, 17, 5, 45, tzinfo=UTC)

GOES = "services.swpc.noaa.gov/json/goes"
FIRMS = "firms.modaps.eosdis.nasa.gov/data/active_fire"
FILES = {
    **{
        f"{GOES}/{rank}/{feed}-1-day.json": f"noaa_swpc/{rank}-{name}.json"
        for rank in ("primary", "secondary")
        for feed, name in (
            ("xrays", "xrays"),
            ("integral-protons", "protons"),
            ("integral-electrons", "electrons"),
            ("magnetometers", "magnetometers"),
        )
    },
    "services.swpc.noaa.gov/json/solar_regions.json": "noaa_swpc/solar_regions.json",
    "services.swpc.noaa.gov/json/edited_events.json": "noaa_swpc/edited_events.json",
    "services.swpc.noaa.gov/text/3-day-solar-geomag-predictions.txt": (
        "noaa_swpc/predictions.txt"
    ),
    "services.swpc.noaa.gov/text/3-day-forecast.txt": "noaa_swpc/forecast.txt",
    "services.swpc.noaa.gov/json/rtsw/rtsw_wind_1m.json": "noaa_rtsw/wind.json",
    "services.swpc.noaa.gov/json/rtsw/rtsw_mag_1m.json": "noaa_rtsw/mag.json",
    f"{FIRMS}/noaa-20-viirs-c2/csv/J1_VIIRS_C2_Global_24h.csv": "nasa_firms/noaa20.csv",
    f"{FIRMS}/noaa-21-viirs-c2/csv/J2_VIIRS_C2_Global_24h.csv": "nasa_firms/noaa21.csv",
    f"{FIRMS}/suomi-npp-viirs-c2/csv/SUOMI_VIIRS_C2_Global_24h.csv": (
        "nasa_firms/suomi.csv"
    ),
    f"{FIRMS}/modis-c6.1/csv/MODIS_C6_1_Global_24h.csv": "nasa_firms/modis.csv",
    "earthquake.usgs.gov/earthquakes/feed/v1.0/summary/2.5_week.geojson": (
        "usgs_quakes/week.geojson"
    ),
    "mesonet.agron.iastate.edu/cgi-bin/request/asos.py": "iem_metar/asos.csv",
    "service.earthscope.org/fdsnws/station/1/query": "earthscope_iu/stations.txt",
}
BUCKETS = {
    "noaa-goes19": "goes19",
    "noaa-goes18": "goes18",
    "noaa-nesdis-n20-pds": "n20",
    "noaa-nesdis-n21-pds": "n21",
    "noaa-nesdis-snpp-pds": "snpp",
}
ROWS = {
    "noaa_swpc": {
        "xrs": 4,
        "protons": 4,
        "electrons": 4,
        "magnetometer": 5,
        "flares": 7,
        "regions": 6,
        "forecast": 6,
        "kp_3h": 24,
    },
    "noaa_rtsw": {"wind": 7, "mag": 6},
    "nasa_firms": {"detections": 5},
    "usgs_quakes": {"events": 3},
    "iem_metar": {"reports": 5},
    "earthscope_iu": {"stations": 4},
    "usgs_landsat": {"scenes": 3},
    "nasa_cmr": {"granules": 6},
    "noaa_delivery": {"granules": 8},
}


@pytest.fixture
def feed(monkeypatch, tmp_path):
    root = tmp_path / "root"
    shutil.copytree(REPO / "constellations", root / "constellations")
    (root / "sources").symlink_to(REPO / "sources")
    feed = Feed()
    for address, name in FILES.items():
        feed.answers[address] = (200, (PAYLOADS / name).read_bytes())
    feed.answers["landsatlook.usgs.gov/stac-server/search"] = _landsat
    feed.answers["cmr.earthdata.nasa.gov/search/granules.json"] = _cmr
    for bucket, name in BUCKETS.items():
        feed.answers[f"{bucket}.s3.amazonaws.com/"] = _bucket(name)
    monkeypatch.setattr(fetch, "HTTPSConnection", feed.connect)
    monkeypatch.setattr(pipeline, "ROOT", root)
    monkeypatch.setattr(pipeline, "find_spec", lambda _: None)
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_LAKE", str(tmp_path / "lake"))
    yield feed
    feed.close()


def _query(handler):
    return {k: v[0] for k, v in parse_qs(urlsplit(handler.path).query).items()}


def _landsat(handler):
    query = _query(handler)
    name = "page2" if "next" in query else "page1"
    page = json.loads((PAYLOADS / f"usgs_landsat/{name}.json").read_text())
    asked = json.loads(query["query"])["platform"]["in"]
    page["features"] = [
        f for f in page["features"] if f["properties"]["platform"] in asked
    ]
    return 200, json.dumps(page).encode()


def _cmr(handler):
    product = _query(handler)["short_name"]
    return 200, (PAYLOADS / f"nasa_cmr/{product}.json").read_bytes()


def _bucket(name):
    recorded = (PAYLOADS / f"noaa_delivery/{name}.xml").read_bytes()
    silent = (PAYLOADS / "noaa_delivery/snpp.xml").read_bytes()

    def answer(handler):
        prefix = f"<Prefix>{_query(handler)['prefix']}</Prefix>".encode()
        return 200, recorded if prefix in recorded else silent

    return answer


def collect(source):
    result = pipeline.run_once(source, now=NOW)
    assert (result.state, result.error) == ("ok", None)
    return result


def table(id):
    return Lake().read(id).to_dataframe()


@pytest.mark.parametrize("source", ROWS)
def test_a_source_stores_its_rows_once(feed, source):
    first = collect(source)
    assert (first.quarantined, first.rejects) == (0, ())
    lake = Lake()
    assert {name: lake.info(f"{source}/{name}").rows for name in ROWS[source]} == (
        ROWS[source]
    )
    second = collect(source)
    assert (second.added, second.revised) == (0, 0)


def test_the_satellite_comes_from_the_row_and_not_from_the_file(feed):
    collect("noaa_swpc")
    lake = Lake()
    for name in ("xrs", "protons", "electrons", "magnetometer"):
        info = lake.info(f"noaa_swpc/{name}")
        assert set(info.platforms) == {"GOES-18", "GOES-19"}
    xrs = table("noaa_swpc/xrs")
    assert set(xrs["band"]) == {"0.1-0.8nm"}
    assert xrs["flux"].between(1e-9, 1e-3).all()
    assert xrs["electron_contaminated"].dtype == bool


def switch_off(group):
    path = pipeline.ROOT / f"constellations/{group}/constellation.toml"
    path.write_text("enabled = false\n" + path.read_text())


def test_a_satellite_that_is_switched_off_is_not_asked_for(feed):
    switch_off("jpss")
    for source in ("nasa_firms", "noaa_delivery", "nasa_cmr"):
        collect(source)
    asked = {host + path for host, path, _ in feed.asked}
    assert not [url for url in asked if re.search("n20|n21|snpp|npp|noaa-2", url)]
    assert {url.partition("/")[0] for url in asked} == {
        "firms.modaps.eosdis.nasa.gov",
        "noaa-goes18.s3.amazonaws.com",
        "noaa-goes19.s3.amazonaws.com",
        "cmr.earthdata.nasa.gov",
    }
    assert set(table("nasa_firms/detections")["platform"]) == {"Aqua"}


def test_a_source_whose_satellites_are_all_switched_off_stops(feed):
    switch_off("landsat")
    with pytest.raises(pipeline.SourceError, match="all its platforms are switched"):
        pipeline.run_once("usgs_landsat", now=NOW)
    assert feed.asked == []


def test_thruster_firings_are_an_on_board_signal(feed):
    collect("noaa_swpc")
    rows = table("noaa_swpc/magnetometer")
    fired = rows[rows["arcjet_flag"]]
    assert [str(time) for time in fired["time"]] == ["2026-12-14 05:43:00"]
    assert load(REPO)[0].datasets["noaa_swpc/magnetometer"].health == "on-board"


def test_a_flare_both_satellites_saw_counts_once(feed):
    collect("noaa_swpc")
    rows = table("noaa_swpc/flares")
    twice = rows[rows["event"] == "1020"]
    assert dict(zip(twice["platform"], twice["preferred"])) == {
        "GOES-18": True,
        "GOES-19": False,
    }
    # One event number with two peaks is two flares.
    assert rows[rows["event"] == "1060"]["preferred"].tolist() == [True, True]
    assert (rows["time"] <= rows["peak"]).all()
    assert (rows["peak"] <= rows["end"]).all()
    largest = rows.loc[rows["peak_flux"].idxmax()]
    assert (largest["flare_class"], largest["peak_flux"]) == ("C2.0", 2.0e-6)


def test_one_peak_counts_once_even_if_the_reports_name_different_regions():
    spec = spec_from_file_location("swpc", REPO / "sources/noaa_swpc/adapter.py")
    adapter = module_from_spec(spec)
    spec.loader.exec_module(adapter)
    peak = datetime(2026, 11, 21, 7, 8, tzinfo=UTC)
    east = {"platform": "GOES-19", "event": "8370", "region": "4578", "peak": peak}
    west = east | {"platform": "GOES-18", "region": "4577"}
    later = west | {"peak": peak + timedelta(minutes=1)}
    assert adapter.distinct([east, west]) == [west]
    assert len(adapter.distinct([east, later])) == 2


def test_flare_positions_say_where_they_come_from(feed):
    collect("noaa_swpc")
    rows = table("noaa_swpc/flares").set_index("event")
    places = {
        event: (row["position_source"], row["hg_lat"], row["hg_lon"])
        for event, row in rows[rows["preferred"]].iterrows()
        if row["region"]
    }
    assert places == {
        "520": ("optical", 15, 59),
        "970": ("event", -5, 90),
        "1020": ("region", -11, 89),
        "1060": ("region", -11, 89),
    }
    unknown = rows[rows["region"] == ""]
    assert unknown["position_source"].tolist() == [""]
    assert unknown["hg_lat"].isna().all()


def change(feed, address, edit):
    """Serve a recorded list again after `edit` has changed it."""
    rows = json.loads(feed.answers[address][1])
    feed.answers[address] = (200, json.dumps(edit(rows)).encode())


REGIONS = "services.swpc.noaa.gov/json/solar_regions.json"
EVENTS = "services.swpc.noaa.gov/json/edited_events.json"


def test_a_flare_keeps_its_position_when_the_feeds_move_on(feed):
    collect("noaa_swpc")
    before = table("noaa_swpc/flares")
    assert "region" in set(before["position_source"])
    # The regions and the optical reports are forgotten before the flares.
    change(feed, REGIONS, lambda rows: [])
    change(feed, EVENTS, lambda rows: [r for r in rows if r["type"] == "XRA"])
    second = collect("noaa_swpc")
    assert second.revised == 0
    assert table("noaa_swpc/flares").equals(before)


def test_a_report_that_moved_or_was_withdrawn_no_longer_counts(feed):
    def move(rows):
        for row in rows:
            if row["bin"] == 1020 and row["observatory"] == "G18":
                peak = datetime.fromisoformat(row["max_datetime"])
                peak += timedelta(minutes=1)
                row["max_datetime"] = peak.strftime("%Y-%m-%dT%H:%M:%S")
        return rows

    def counted():
        rows = table("noaa_swpc/flares")
        rows = rows[rows["preferred"] & (rows["event"] == "1020")]
        return rows[["platform", "peak"]].values.tolist()

    collect("noaa_swpc")
    ((_, before),) = counted()
    change(feed, EVENTS, move)
    collect("noaa_swpc")
    ((platform, after),) = counted()
    assert (platform, after - before) == ("GOES-18", timedelta(minutes=1))
    assert collect("noaa_swpc").revised == 0
    # Only the other satellite still reports it, and then nobody does.
    change(
        feed,
        EVENTS,
        lambda rows: [r for r in rows if (r["bin"], r["observatory"]) != (1020, "G18")],
    )
    collect("noaa_swpc")
    assert [platform for platform, _ in counted()] == ["GOES-19"]
    change(feed, EVENTS, lambda rows: [r for r in rows if r["bin"] != 1020])
    collect("noaa_swpc")
    assert counted() == []


def test_a_flare_is_placed_with_a_region_the_feed_has_forgotten(feed):
    flares = feed.answers[EVENTS]
    change(feed, EVENTS, lambda rows: [])
    collect("noaa_swpc")
    change(feed, REGIONS, lambda rows: [])
    feed.answers[EVENTS] = flares
    collect("noaa_swpc")
    rows = table("noaa_swpc/flares").set_index("event")
    assert set(rows.loc["1020", "position_source"]) == {"region"}


def test_a_flare_still_counts_once_when_half_of_it_left_the_feed(feed):
    def starts(rows, observatory, time=None):
        (row,) = [
            r for r in rows if r["bin"] == 1020 and r["observatory"] == observatory
        ]
        row["begin_datetime"] = time or row["begin_datetime"]
        return row["begin_datetime"]

    def earlier_on_goes_18(rows):
        starts(rows, "G18", "2026-12-16T12:10:00")
        return rows

    change(feed, EVENTS, earlier_on_goes_18)
    collect("noaa_swpc")
    before = table("noaa_swpc/flares")
    assert before[before["event"] == "1020"]["preferred"].sum() == 1
    change(
        feed,
        EVENTS,
        lambda rows: [r for r in rows if r["begin_datetime"] >= starts(rows, "G19")],
    )
    collect("noaa_swpc")
    assert table("noaa_swpc/flares").equals(before)


def test_regions_leave_out_the_far_side_and_the_day_under_way(feed):
    collect("noaa_swpc")
    rows = table("noaa_swpc/regions")
    newest = rows[rows["time"] == rows["time"].max()]
    # East is negative, the opposite of the feed's own longitude column.
    assert newest[["region", "hg_lat", "hg_lon"]].values.tolist() == [["4592", 18, -11]]
    assert str(newest["time"].iloc[0]) == "2026-12-17 00:00:00"
    assert "S11W0*" not in rows.to_string()


def test_the_outlook_keeps_each_bulletin_under_its_issue_time(feed):
    collect("noaa_swpc")
    rows = table("noaa_swpc/forecast")
    kp = rows[rows["product"] == "3-day forecast"].sort_values("day")
    assert kp["kp"].tolist() == [3.67, 2.67, 2.67]
    assert {str(t) for t in kp["time"]} == {"2026-12-17 00:30:00"}
    intervals = table("noaa_swpc/kp_3h").sort_values("valid")
    assert set(intervals["time"]) == set(kp["time"])
    assert intervals["valid"].diff().dropna().eq(timedelta(hours=3)).all()
    assert intervals["kp"].tolist()[:4] == [2.33, 2.33, 2.67, 3.67]
    maxima = intervals.groupby(intervals["valid"].dt.date).kp.max()
    assert maxima.tolist() == kp["kp"].tolist()
    chances = rows[rows["product"] == "3-day predictions"]
    assert chances[["class_m", "class_x", "proton"]].values.tolist() == [[1, 1, 1]] * 3
    assert chances["kp"].isna().all()


def test_the_solar_wind_keeps_every_craft_and_its_flags(feed):
    collect("noaa_rtsw")
    wind = table("noaa_rtsw/wind")
    assert set(wind["platform"]) == {"SOLAR-1", "ACE", "IMAP"}
    assert set(wind[wind["active"]]["platform"]) == {"SOLAR-1"}
    # A minute without a speed is still a row, so that gaps and dropouts differ.
    assert wind["speed"].isna().sum() == 1
    flags = [name for name in wind if name.endswith("_flag")]
    assert len(flags) == 7
    assert Lake().info("noaa_rtsw/mag").attrs["frame"] == "space"


def test_low_confidence_fires_are_left_out_and_counted(feed):
    result = collect("nasa_firms")
    assert result.excluded == 2
    rows = table("nasa_firms/detections")
    assert set(rows["confidence"]) == {"nominal", "high", "82", "60"}
    assert set(zip(rows["platform"], rows["instrument"])) == {
        ("NOAA-20", "VIIRS"),
        ("NOAA-21", "VIIRS"),
        ("Aqua", "MODIS"),
    }
    assert str(rows["time"].min()) == "2026-12-16 00:07:00"


def test_a_silent_satellite_is_a_success_without_rows(feed):
    for source in ("nasa_firms", "noaa_delivery"):
        result = collect(source)
        asked = {
            status for url, status in result.requests if "suomi" in url or "snpp" in url
        }
        assert asked == {200}
        stored = [id for id in result.changed if id.startswith(source)]
        assert "Suomi NPP" not in Lake().info(stored[0]).platforms


WEEK = "earthquake.usgs.gov/earthquakes/feed/v1.0/summary/2.5_week.geojson"


def test_an_event_the_usgs_renames_or_lowers_is_not_kept_twice(feed):
    collect("usgs_quakes")
    before = set(table("usgs_quakes/events")["id"])
    feature = json.loads(feed.answers[WEEK][1])["features"]
    oldest = min(feature, key=lambda f: f["properties"]["time"])["id"]
    renamed, lowered = [f["id"] for f in feature if f["id"] in before - {oldest}][:2]

    def edit(page):
        for event in page["features"]:
            if event["id"] == renamed:
                event["id"] = "us7000test"
            if event["id"] == lowered:
                event["properties"]["mag"] = 2.4
        return page

    change(feed, WEEK, edit)
    result = collect("usgs_quakes")
    assert (result.added, result.removed) == (1, 2)
    after = set(table("usgs_quakes/events")["id"])
    assert after == before - {renamed, lowered} | {"us7000test"}


def test_quake_depth_becomes_an_elevation(feed):
    assert collect("usgs_quakes").excluded == 1  # an explosion
    rows = table("usgs_quakes/events")
    np.testing.assert_allclose(rows["elevation"], -1000 * rows["depth"])
    assert (rows["depth"] < 0).any()
    assert rows["url"].str.startswith("https://earthquake.usgs.gov/").all()


def test_airport_codes_and_units_are_made_the_same(feed):
    assert collect("iem_metar").excluded == 2
    rows = table("iem_metar/reports").set_index("station")
    assert set(rows.index) == {"CYVR", "EGLL", "KSEA", "PANC"}
    assert rows.loc["KSEA", "wind_speed"] == pytest.approx(7 * 0.514444)
    assert rows.loc["KSEA", "elevation"] == 137
    assert np.isnan(rows.loc["EGLL", "pressure"])
    (_, path, _), *more = feed.asked
    query = parse_qs(urlsplit(path).query)
    assert not more
    assert len(query["station"]) == 140
    assert (query["sts"], query["ets"]) == (
        ["2026-12-16T05:45Z"],
        ["2026-12-17T05:45Z"],
    )


def test_a_station_still_open_has_no_end(feed):
    collect("earthscope_iu")
    rows = table("earthscope_iu/stations").set_index("station")
    assert rows["end"].isna().to_dict() == {
        "AAE": False,
        "AAE1": False,
        "ADK": True,
        "AFI": True,
    }
    assert rows.loc["ADK", "label"] == "Adak, Aleutian Islands, Alaska"


def test_landsat_pages_are_followed_without_the_image_links(feed):
    collect("usgs_landsat")
    assert len(feed.asked) == 4, "two pages for each satellite"
    assert all("-assets" in path for _, path, _ in feed.asked)
    rows = table("usgs_landsat/scenes")
    assert set(rows["platform"]) == {"Landsat 8", "Landsat 9"}
    assert (rows["latency_s"] > 0).all()
    assert rows["geometric_rmse"].notna().sum() >= 1
    # A scene cut in two by the date line is centred on it, not on Greenwich.
    across = rows[rows["lon"].abs() > 170]
    assert across["lat"].tolist() == pytest.approx([51.7], abs=0.1)
    assert across["lon"].tolist() == pytest.approx([-178.8], abs=0.1)


def test_catalogued_granules_know_their_delay(feed):
    collect("nasa_cmr")
    rows = table("nasa_cmr/granules")
    hours = rows.groupby("product")["latency_s"].min() / 3600
    assert hours["GPM_2ADPR"] == pytest.approx(18.6, abs=0.1)
    assert hours["MYD14"] < 3
    assert set(rows[rows["product"] == "MYD14"]["platform"]) == {"Aqua"}


def test_a_full_catalog_page_is_followed_by_the_next(monkeypatch):
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    spec = spec_from_file_location("cmr", REPO / "sources/nasa_cmr/adapter.py")
    adapter = module_from_spec(spec)
    spec.loader.exec_module(adapter)
    page, meta = PAYLOADS / "nasa_cmr/MYD14.json", {"url": "https://x/?a=b&page_num=1"}
    assert adapter.follow(page, meta) == []
    monkeypatch.setattr(adapter, "PAGE", 2)
    assert adapter.follow(page, meta) == [{"url": "https://x/?a=b&page_num=2"}]
    # The adapter takes a full page from the size its source asks for.
    urls = [url for r in load(REPO)[0].sources["nasa_cmr"].requests for url in r.urls]
    assert all("page_size=2000&" in url for url in urls)


def test_deliveries_are_known_without_a_download(feed):
    collect("noaa_delivery")
    assert all(path.startswith("/?list-type=2") for _, path, _ in feed.asked)
    rows = table("noaa_delivery/granules")
    assert set(zip(rows["platform"], rows["instrument"])) == {
        ("GOES-19", "GLM"),
        ("GOES-18", "SUVI"),
        ("NOAA-20", "ATMS"),
        ("NOAA-21", "VIIRS"),
    }
    assert rows["latency_s"].between(0, 4 * 3600).all()


def test_imported_datasets_share_the_columns_pages_fall_back_on():
    datasets = load(REPO)[0].datasets
    for live, old in (
        ("nasa_firms/detections", "nasa_firms/detections_thinned"),
        ("nasa_firms/detections", "nasa_firms/summit_pixels"),
        ("noaa_swpc/xrs", "noaa_swpc/xrs_15m"),
        ("iem_metar/reports", "iem_metar/reports_3h"),
    ):
        assert datasets[old].origin == "import"
        assert datasets[old].columns.keys() <= datasets[live].columns.keys()
        assert datasets[old].primary == datasets[live].primary
        for name, column in datasets[old].columns.items():
            assert column.units == datasets[live].columns[name].units
