"""The sources whose files need an adapter, run on recorded answers.

The manifests and adapters are the real ones in `sources/`. The payloads were recorded
on 16 and 17 December 2026 and trimmed: the GLM files keep only their flash variables,
the notices a few volcanoes and no staff contacts, the pages their main text.
"""

import json
import re
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from test_fetch import Feed

from constellation_insights.collection import fetch, pipeline
from constellation_insights.config import validate
from constellation_insights.config.declare import load
from constellation_insights.storage.contract import build
from constellation_insights.storage.lake import Lake

PAYLOADS = Path(__file__).parent / "payloads/adapters"
NOW = datetime(2026, 12, 17, 5, 45, tzinfo=UTC)
SOURCES = ("celestrak_gp", "noaa_glm", "noaa_ospo", "usgs_hans")


@pytest.fixture
def feed(monkeypatch, tmp_path):
    feed = Feed()
    monkeypatch.setattr(fetch, "HTTPSConnection", feed.connect)
    monkeypatch.setattr(pipeline, "find_spec", lambda _: None)
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_LAKE", str(tmp_path / "lake"))
    yield feed
    feed.close()


def collect(source_id, now=NOW):
    result = pipeline.run_once(source_id, now=now)
    assert (result.state, result.error, result.rejects) == ("ok", None, ())
    return result


def rows(id, **where):
    """One dict per stored row, in order of time."""
    data = Lake().read(id, where=[(name, "==", v) for name, v in where.items()])
    columns = {name: var.values.tolist() for name, var in data.variables.items()}
    return [dict(zip(columns, row)) for row in zip(*columns.values())]


def test_the_manifests_have_no_problems():
    files = tuple(f"sources/{id}/" for id in SOURCES)
    problems = [e for e in validate.run(pipeline.ROOT) if e.file.startswith(files)]
    assert problems == []
    assert set(SOURCES) <= load(pipeline.ROOT)[0].sources.keys()


# Orbits


def orbits(feed, **changes):
    """Answer every CelesTrak query with the recorded elements of that satellite."""
    elements = json.loads((PAYLOADS / "celestrak.json").read_text())
    serve(feed, elements, **changes)
    return elements


def serve(feed, elements, **changes):
    def answer(handler):
        norad = handler.path.partition("CATNR=")[2].partition("&")[0]
        return 200, json.dumps([elements[norad] | changes]).encode()

    feed.answers["celestrak.org/NORAD/elements/gp.php"] = answer


def test_only_enabled_satellites_are_asked_for(feed):
    orbits(feed)
    result = collect("celestrak_gp")
    asked = [url.partition("CATNR=")[2].partition("&")[0] for url, _ in result.requests]
    platforms = load(pipeline.ROOT)[0].platforms
    enabled = {id: p.name for id, p in platforms.items() if p.location == "orbit"}
    assert sorted(asked) == sorted(enabled)
    stored = Lake().info("celestrak_gp/ephemeris").platforms
    assert stored.keys() == set(enabled.values())


def test_satellites_that_are_switched_off_are_not_asked_for(
    feed, ospo, monkeypatch, tmp_path
):
    shutil.copytree(pipeline.ROOT / "constellations", tmp_path / "constellations")
    (tmp_path / "sources").symlink_to(pipeline.ROOT / "sources")
    group = tmp_path / "constellations/jpss/constellation.toml"
    group.write_text("enabled = false\n" + group.read_text())
    monkeypatch.setattr(pipeline, "ROOT", tmp_path)
    assert validate.run(tmp_path) == []
    orbits(feed)
    collect("celestrak_gp")
    collect("noaa_ospo")
    asked = " ".join(path for _, path, _ in feed.asked)
    assert "CATNR=60133" in asked and "goes/status.html" in asked
    assert not re.search("43013|54234|37849|jpss", asked)


def test_a_group_is_switched_on_in_its_own_file_alone(feed, monkeypatch, tmp_path):
    shutil.copytree(pipeline.ROOT / "constellations", tmp_path / "constellations")
    shutil.copytree(pipeline.ROOT / "sources", tmp_path / "sources")
    for slug in ("himawari", "meteosat", "copernicus"):
        group = tmp_path / f"constellations/{slug}/constellation.toml"
        text = group.read_text()
        assert "enabled = false" in text
        group.write_text(text.replace("enabled = false", "enabled = true"))
    assert validate.run(tmp_path) == []
    monkeypatch.setattr(pipeline, "ROOT", tmp_path)
    elements = orbits(feed)
    for number in ("41836", "54743", "41335", "43437"):
        elements[number] = elements["60133"] | {"NORAD_CAT_ID": int(number)}
    serve(feed, elements)
    collect("celestrak_gp")
    shown = Lake().info("celestrak_gp/ephemeris").platforms.keys()
    assert {"Himawari-9", "Meteosat-12", "Sentinel-3A", "Sentinel-3B"} <= shown


def test_a_new_satellite_needs_its_number_in_the_source(feed, monkeypatch, tmp_path):
    shutil.copytree(pipeline.ROOT / "constellations", tmp_path / "constellations")
    shutil.copytree(pipeline.ROOT / "sources", tmp_path / "sources")
    (tmp_path / "constellations/terra").mkdir()
    (tmp_path / "constellations/terra/constellation.toml").write_text(
        'name = "Terra"\nagency = "NASA"\n[satellites.25994]\nname = "Terra"\n'
    )

    def problems():
        return [str(p) for p in validate.run(tmp_path) if "celestrak" in p.file]

    (problem,) = problems()
    assert "add CATNR=25994 for Terra" in problem
    source = tmp_path / "sources/celestrak_gp/source.toml"
    text = source.read_text().replace(
        "each = { norad = [", 'each = { norad = ["25994", '
    )
    source.write_text(text)
    assert problems() == []
    monkeypatch.setattr(pipeline, "ROOT", tmp_path)
    elements = orbits(feed)
    elements["25994"] = elements["27424"] | {"NORAD_CAT_ID": 25994}
    serve(feed, elements)
    collect("celestrak_gp")
    assert "Terra" in Lake().info("celestrak_gp/ephemeris").platforms


def test_positions_run_from_a_week_ago_to_three_days_ahead(feed):
    orbits(feed)
    collect("celestrak_gp")
    track = rows("celestrak_gp/ephemeris", platform="NOAA-20")
    times = [row["time"] for row in track]
    assert times[0] == datetime(2026, 12, 10, 5)
    assert times[-1] == datetime(2026, 12, 20, 5)
    assert set(np.diff(times)) == {timedelta(minutes=1)}
    ahead = [time > datetime(2026, 12, 17, 5) for time in times]
    assert [row["predicted"] for row in track] == ahead
    # JPSS flies at about 824 km, and the height above the ellipsoid varies by 20 km.
    heights = [row["elevation"] for row in track]
    assert 800e3 < min(heights) < max(heights) < 860e3
    assert {row["elevation"] % 1 for row in track} == {0}

    (elements,) = rows("celestrak_gp/elements", platform="NOAA-20")
    assert 800 < elements["perigee"] < elements["apogee"] < 840
    assert elements["mean_motion"] == pytest.approx(14.195, abs=1e-2)
    assert elements["norad"] == "43013"


def test_a_geostationary_track_is_not_a_staircase(feed):
    orbits(feed)
    collect("celestrak_gp")
    lat = [r["lat"] for r in rows("celestrak_gp/ephemeris", platform="GOES-19")]
    assert len(set(lat)) > 1000
    steps = np.abs(np.diff(lat))
    assert 0 < np.median(steps) < 0.001


def test_later_runs_only_renew_what_newer_elements_improve(feed):
    orbits(feed)
    collect("celestrak_gp")
    again = collect("celestrak_gp", NOW + timedelta(minutes=10))
    assert (again.added, again.revised) == (0, 0)
    before = rows("celestrak_gp/ephemeris", platform="Aqua")
    (elements,) = rows("celestrak_gp/elements", platform="Aqua")
    epoch, day_before = elements["time"], datetime(2026, 12, 16, 11)

    orbits(feed, EPOCH="2026-12-17T09:00:00.000000", MEAN_ANOMALY=10)
    result = collect("celestrak_gp", NOW + timedelta(hours=6))
    assert result.added == 10 * 6 * 60 + 10  # six more hours, and the new elements
    after = rows("celestrak_gp/ephemeris", platform="Aqua")
    renewed = [new["time"] for old, new in zip(before, after) if old != new]
    assert min(renewed) == min(epoch.replace(second=0, microsecond=0), day_before)
    assert not any(
        r["predicted"] for r in after if r["time"] <= datetime(2026, 12, 17, 11)
    )


def test_old_elements_are_kept_without_positions(feed):
    orbits(feed, EPOCH="2026-12-01T00:00:00.000000")
    collect("celestrak_gp")
    assert Lake().info("celestrak_gp/elements").rows == 10
    assert Lake().info("celestrak_gp/ephemeris") is None


def test_a_satellite_without_elements_fails_by_number(feed):
    feed.answers["celestrak.org/NORAD/elements/gp.php"] = (200, b"No GP data found")
    result = pipeline.run_once("celestrak_gp", now=NOW)
    assert result.state == "failed"
    assert "no elements for 60133: No GP data found" in result.error


def without(feed, gone):
    """CelesTrak answers 404 for a satellite that is no longer in its catalog."""
    found = feed.answers["celestrak.org/NORAD/elements/gp.php"]

    def answer(handler):
        return (404,) if f"CATNR={gone}&" in handler.path else found(handler)

    feed.answers["celestrak.org/NORAD/elements/gp.php"] = answer


def test_a_satellite_that_came_down_does_not_stop_the_others(feed):
    orbits(feed)
    without(feed, 37849)
    result = collect("celestrak_gp")
    assert len(Lake().info("celestrak_gp/ephemeris").platforms) == 9
    assert "CATNR=37849" in result.warnings[0] and "404" in result.warnings[0]
    feed.answers["celestrak.org/NORAD/elements/gp.php"] = (404,)
    assert pipeline.run_once("celestrak_gp", now=NOW).state == "failed"


def test_a_falling_satellite_has_positions_until_it_is_down(feed):
    # Such drag brings it down within days.
    orbits(feed, MEAN_MOTION=16.4, ECCENTRICITY=0.0005, BSTAR=0.01)
    collect("celestrak_gp")
    heights = [r["elevation"] for r in rows("celestrak_gp/ephemeris")]
    assert len(heights) < 10 * 10 * 24 * 60
    assert all(height > 0 for height in heights)


def test_a_refused_day_leaves_positions_for_the_next(feed):
    orbits(feed)
    collect("celestrak_gp")
    feed.answers["celestrak.org/NORAD/elements/gp.php"] = (403, b"")
    refused = NOW + timedelta(hours=6)
    assert pipeline.run_once("celestrak_gp", now=refused).state == "blocked"
    again = refused + timedelta(days=1)
    last = Lake().info("celestrak_gp/ephemeris").last
    assert last > again + timedelta(days=1), "a second refusal does no harm either"


def test_a_refusal_by_celestrak_pauses_it_for_a_day(feed):
    feed.answers["celestrak.org/NORAD/elements/gp.php"] = (403, b"")
    assert pipeline.run_once("celestrak_gp", now=NOW).state == "blocked"
    asked = len(feed.asked)
    later = pipeline.run_once("celestrak_gp", now=NOW + timedelta(hours=23))
    assert (later.state, len(feed.asked)) == ("blocked", asked)


# Lightning


@pytest.fixture
def glm(feed):
    for craft in ("18", "19"):
        files = {
            f"GLM-L2-LCFA/2026/351/{path.name[27:29]}/{path.name}": (
                path.read_bytes(),
                datetime(2026, 12, 17, 4, 1, tzinfo=UTC),
            )
            for path in PAYLOADS.glob(f"OR_GLM-L2-LCFA_G{craft}_*.nc")
        }
        feed.bucket(f"noaa-goes{craft}", files)


def test_every_flash_of_both_satellites_is_stored(glm):
    collect("noaa_glm")
    ledger = rows("noaa_glm/granules")
    counts = [(r["platform"], r["flashes"]) for r in ledger]
    # A file without lightning reports a missing count, which means zero.
    assert counts == [("GOES-18", 4), ("GOES-18", 0), ("GOES-19", 118)]
    stored = Lake().info("noaa_glm/flashes").platforms
    assert {name: p["rows"] for name, p in stored.items()} == {
        "GOES-18": 4,
        "GOES-19": 118,
    }
    data = Lake().read("noaa_glm/granules")
    observed = (data["end"].values - data["time"].values) / np.timedelta64(1, "s")
    assert observed.tolist() == [20, 20, 20]

    again = collect("noaa_glm", NOW + timedelta(minutes=10))
    assert (again.added, again.revised) == (0, 0)
    assert not [url for url, _ in again.requests if url.endswith(".nc")]


def test_flashes_have_the_units_of_the_manifest(glm):
    collect("noaa_glm")
    data = Lake().read("noaa_glm/flashes")
    start, end = np.datetime64("2026-12-17T03:47:15"), np.datetime64("2026-12-17T04:01")
    assert ((data["time"].values > start) & (data["time"].values < end)).all()
    assert (data["energy"].units, data["area"].units) == ("fJ", "km2")
    # The detector resolves about a femtojoule, on pixels of some 8 km.
    assert 1 < data["energy"].min() < np.median(data["energy"]) < 10_000
    assert 50 < np.median(data["area"]) < 10_000
    assert 0 <= data["duration"].min() and data["duration"].max() < 20
    assert set(data["quality"].values.tolist()) <= {0, 1, 3, 5}
    assert np.isnan(data["elevation"]).all()


# Volcano notices


@pytest.fixture
def hans(feed):
    recorded = json.loads((PAYLOADS / "hans.json").read_text(encoding="utf-8"))
    api = "volcanoes.usgs.gov/hans-public/api/"

    def publish():
        for path, body in {
            "volcano/getUSVolcanoes": recorded["getUSVolcanoes"],
            "notice/getRecentNotices": recorded["getRecentNotices"],
            **{
                f"notice/getNoticeParts/{k}": v
                for k, v in recorded["getNoticeParts"].items()
            },
        }.items():
            feed.answers[api + path] = (200, json.dumps(body).encode())

    publish()
    return recorded, publish


def test_a_notice_is_linked_to_the_volcanoes_it_covers(hans):
    collect("usgs_hans")
    found = rows("usgs_hans/notices")

    def covered(text):
        return {
            (r["volcano"], r["scope"], r["alert"]) for r in found if text in r["notice"]
        }

    assert covered("AVO-2026-12-11") == {("Great Sitkin", "site", "WATCH")}
    # A section for each volcano, one of them without an alert level.
    assert covered("HVO-2026-12-03") == {
        ("Mauna Loa", "site", "NORMAL"),
        ("Hualalai", "site", "NORMAL"),
        ("Haleakala", "site", "NORMAL"),
        ("Mauna Kea", "site", "NORMAL"),
        ("Kama'ehuakanaloa", "site", ""),
    }
    # One text for the region, which spells Kīlauea with its macron.
    assert covered("HVO-2026-12-15") == {
        ("Mauna Loa", "regional", ""),
        ("Kilauea", "regional", ""),
    }
    cascades = covered("CVO-2026-12-11")
    assert len(cascades) == 10
    assert ("Mount St. Helens", "regional", "NORMAL") in cascades

    (sitkin,) = [row for row in found if row["volcano"] == "Great Sitkin"]
    assert sitkin["time"] == datetime(2026, 12, 11, 20, 56, 26)
    assert sitkin["title"] == "AVO · Weekly Update"
    assert sitkin["url"].endswith("notice/DOI-USGS-AVO-2026-12-11T19:31:12+00:00")
    assert 0 < len(sitkin["summary"]) <= 225 and "<" not in sitkin["summary"]
    (listed,) = rows("usgs_hans/volcanoes", volcano="Great Sitkin")
    place = ("lat", "lon", "elevation", "vnum")
    assert [sitkin[k] for k in place] == [listed[k] for k in place]


def test_only_new_notices_are_downloaded(hans):
    recorded, publish = hans
    assert len(collect("usgs_hans").requests) == 6
    again = collect("usgs_hans", NOW + timedelta(hours=1))
    assert (len(again.requests), again.added, again.revised) == (2, 0, 0)

    id = "DOI-USGS-HVO-2026-12-17T06:00:00+00:00"
    recorded["getRecentNotices"].append(
        recorded["getRecentNotices"][0]
        | {"notice_identifier": id, "sent_unixtime": 1797487200, "obs_abbr": "hvo"}
    )
    parts = recorded["getNoticeParts"]["DOI-USGS-HVO-2026-12-15T22:52:12+00:00"]
    section = parts["sections"][0] | {"summary": "<p>The network is down.</p>"}
    recorded["getNoticeParts"][id] = parts | {
        "notice_identifier": id,
        "sent_utc": "2026-12-17 06:00:00",
        "sections": [section],
    }
    publish()
    new = collect("usgs_hans", NOW + timedelta(hours=2))
    assert len(new.requests) == 3
    # It names no volcano, so it is stored without a position rather than lost.
    (row,) = rows("usgs_hans/notices", notice=id)
    assert (row["scope"], row["volcano"]) == ("observatory", "")
    assert np.isnan([row["lat"], row["lon"], row["elevation"]]).all()


# Operator status


@pytest.fixture
def ospo(feed):
    pages = {}
    for group in ("goes", "jpss"):
        address = f"www.ospo.noaa.gov/operations/{group}/status.html"
        pages[group] = address, (PAYLOADS / f"ospo_{group}.html").read_text()
        feed.answers[address] = (200, pages[group][1].encode())
    return pages


def test_the_statement_for_each_craft_is_kept_with_its_date(ospo):
    collect("noaa_ospo")
    found = {row["platform"]: row for row in rows("noaa_ospo/status")}
    assert found.keys() == {"GOES-19", "GOES-18", "NOAA-21", "NOAA-20", "Suomi NPP"}
    assert {row["time"] for row in found.values()} == {datetime(2026, 11, 5)}
    goes = found["GOES-19"]
    assert goes["status"] == "GOES-East"
    assert goes["notes"].startswith("GOES-19 became GOES-EAST on April 7th, 2025")
    assert "GLM green" in goes["instruments"] and "EPS green" in goes["subsystems"]
    assert goes["url"] == "https://www.ospo.noaa.gov/operations/goes/status.html"
    # GOES-18 has no coronagraph, so its table was not mixed with its neighbour's.
    assert (
        "CCOR" in goes["instruments"] and "CCOR" not in found["GOES-18"]["instruments"]
    )
    assert "CrIS red" in found["Suomi NPP"]["instruments"]
    assert "GPS yellow" in found["Suomi NPP"]["subsystems"]


@pytest.mark.parametrize(
    ("before", "after", "problem"),
    [
        ("NOAA-20 Spacecraft Status", "NOAA 20 Status", "Spacecraft Status Summary"),
        ("Last Updated:", "Changed:", "Last Updated"),
        (">Instrument<", ">Payload<", "NOAA-21 has no 'Instrument'"),
        ("<strong>RED</strong>", "<strong>SEE NOTE</strong>", "unknown status"),
    ],
)
def test_a_changed_page_fails_instead_of_losing_a_craft(
    feed, ospo, before, after, problem
):
    address, page = ospo["jpss"]
    assert before in page
    feed.answers[address] = (200, page.replace(before, after).encode())
    result = pipeline.run_once("noaa_ospo", now=NOW)
    assert result.state == "failed" and problem in result.error
    assert Lake().info("noaa_ospo/status") is None


# The samples that came with Orbital


@pytest.mark.parametrize(
    ("file", "short"),
    [("samples/lightning.json", "weekly_sample"), ("storms.json", "storm_cases")],
)
def test_the_bundled_lightning_fits_its_declaration(file, short):
    records = json.loads((pipeline.ROOT / "data" / file).read_text())["records"]
    columns = {name: [r[name] for r in records] for name in ("time", "lat", "lon")}
    columns["platform"] = [r["platform"] for r in records]
    columns["energy"] = [r["value"] for r in records]
    # The label reads "GOES-19 GLM · 6773".
    columns["flash"] = [int(r["label"].rpartition(" ")[2]) for r in records]
    if short == "storm_cases":
        columns["storm"] = [r["storm"] for r in records]
    dataset = load(pipeline.ROOT)[0].datasets[f"noaa_glm/{short}"]
    stored, rejects = build(dataset, columns)
    assert rejects == []
    assert len(set(stored["_key"].tolist())) == len(records)
