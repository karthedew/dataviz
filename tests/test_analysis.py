import runpy
import shlex
from datetime import UTC, datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlsplit
from xml.etree import ElementTree

import icechunk as ic
import numpy as np
import pytest
import xarray as xr
import zarr

from constellation_data.analysis import context_data
from constellation_data.storage.store import Atlas, repository
from constellation_insights.config.catalog import ROOT, STUDIES
from constellation_insights.science import analysis


@pytest.fixture(scope="module")
def app():
    return runpy.run_path(str(ROOT / "notebooks/analysis.py"))["app"]


@pytest.fixture(autouse=True)
def no_archive(tmp_path, monkeypatch):
    """The weekly snapshot has to work in a checkout that collected nothing."""
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_LAKE", str(tmp_path / "lake"))


@pytest.fixture
def atlas(monkeypatch):
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_SNAPSHOT", raising=False)
    return Atlas(ic.Repository.create(ic.in_memory_storage()))


def test_utc_selection_and_empty_intervals():
    start = datetime(2026, 1, 1, 18, 30, tzinfo=timezone(timedelta(hours=-6)))
    end = datetime(2026, 1, 2, 5, tzinfo=UTC)
    readings = xr.Dataset(
        {"value": ("obs", [9, 2, 3, 5, 8, 7, 10])},
        coords={
            "time": (
                "obs",
                np.datetime64("2026-01-02T00:00:00")
                + np.array([29, 30, 65, 65, 181, 200, 300], dtype="timedelta64[m]"),
            )
        },
        attrs={"unit": "°C"},
    )
    selected = analysis.select(readings, start, end, minimum=3)
    result = analysis.aggregate(selected, start, end, "1h", "mean")
    np.testing.assert_array_equal(result["count"], [0, 2, 0, 2, 0])
    np.testing.assert_array_equal(result["value"], [np.nan, 4, np.nan, 7.5, np.nan])
    assert analysis.preview(selected)["unit"].eq("°C").all()
    svg = analysis.chart_svg(result.assign(trend=result["value"]), "A & B")
    chart = ElementTree.fromstring(svg)
    assert chart.find("path[@stroke-dasharray]").attrib["d"].count("M") == 2
    with pytest.raises(ValueError, match="end"):
        analysis.select(readings, end, start)


@pytest.mark.parametrize("study", STUDIES)
def test_analysis_opens_each_feed(app, atlas, study):
    _, defs = app.run(defs={"atlas": atlas, "params": {"study": study}})
    assert defs["study"] == study
    assert defs["summary"]["count"].sum() == atlas.study(study).sizes["obs"]
    assert defs["results"]["trend"].isna().equals(defs["summary"]["value"].isna())
    assert defs["intervals"]["statistic"].eq("median").all()


def test_storm_region_and_minimum_from_dashboard(app, atlas):
    region = atlas.storms().attrs["storms"][-1]["id"]
    params = {"study": "storms", "storm": region, "min": "100"}
    _, defs = app.run(defs={"atlas": atlas, "params": params})
    assert set(defs["records"]["storm"]) == {region}
    assert defs["records"]["value"].min() >= 100
    assert defs["interval"].value == "1min"
    assert defs["model"].degree() == 1
    assert defs["results"]["residual"].mean() == pytest.approx(0)


@pytest.mark.parametrize(
    ("study", "token"),
    [("earthquake", "3.6"), ("weather", "2.6"), ("space_weather", "3.1")],
)
def test_story_group_survives_analysis_and_editor(app, atlas, study, token):
    params = {"study": study, "snapshot": atlas.snapshot, "story": token}
    _, defs = app.run(defs={"atlas": atlas, "params": params})
    assert defs["story_key"] == token
    assert f"--story={token}" in shlex.split(defs["edit_command"])
    frame = defs["records"]
    assert frame.time_utc.is_monotonic_increasing
    assert len(frame) == defs["summary"]["count"].sum() > 0
    if study == "earthquake":
        assert len(frame) == int((atlas.study(study).depth_km >= 300).sum())
        assert frame.depth_km.min() >= 300
    elif study == "weather":
        assert frame.value.max() < 0
    else:
        assert len(frame) == 2


def test_no_observations_keeps_counts_and_skips_fit(app, atlas):
    params = {"study": "earthquake", "min": "999"}
    _, defs = app.run(defs={"atlas": atlas, "params": params})
    assert defs["records"].empty
    assert defs["model"] is None
    assert defs["results"]["trend"].isna().all()
    assert defs["summary"]["count"].eq(0).all()


@pytest.mark.parametrize("degree", [0, 1, 2])
def test_model_and_editor_reproduce_a_dashboard_selection(app, atlas, degree):
    params = {
        "study": "space_weather",
        "interval": "6h",
        "statistic": "max",
        "degree": str(degree),
        "start": "2026-12-12T00:00:00",
        "end": "2026-12-15T00:00:00",
        "min": "0.5",
    }
    _, defs = app.run(defs={"atlas": atlas, "params": params})
    assert defs["model"].degree() == degree
    assert len(defs["intervals"]) == 12
    assert defs["results"]["residual"].mean() == pytest.approx(0)
    command = shlex.split(defs["edit_command"])
    flags = dict(
        arg.removeprefix("--").split("=", 1)
        for arg in command[command.index("--") + 1 :]
    )
    assert flags == {**params, "snapshot": atlas.snapshot}


def test_analysis_pins_requested_version(app, tmp_path, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORE", str(tmp_path))
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_SNAPSHOT", raising=False)
    repo = repository()
    first = Atlas(repo).snapshot
    session = repo.writable_session("main")
    zarr.open_group(session.store, mode="a").attrs["revision"] = 2
    latest = session.commit("Advance the branch")
    _, pinned = app.run(defs={"params": {"snapshot": first}})
    _, default = app.run()
    assert pinned["atlas"].snapshot == first
    assert default["atlas"].snapshot == latest


def test_storm_editor_replays_sources_and_window(app, atlas, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_EDITOR_PORT", "8776")
    params = {"study": "storms", "storm": "chaco", "snapshot": atlas.snapshot}
    _, defs = app.run(defs={"atlas": atlas, "params": params})
    link = urlsplit(defs["editor_link"])
    assert link.netloc == "127.0.0.1:8776"
    query = dict(parse_qsl(link.query))
    assert params.items() <= query.items()
    assert "access_token" not in query
    assert query["body"] == "60133"
    assert query["compare"] == "orbits,observations/weather"
    tracks = defs["datasets"]["orbits"]
    assert tracks.satellite.values.tolist() == ["60133"]
    assert tracks.sizes["time"] > 0
    readings = defs["datasets"]["observations/weather"]
    assert (readings.time >= np.datetime64(query["start"])).all()
    assert (readings.time < np.datetime64(query["end"])).all()
    assert (
        defs["aligned"]["observations/weather rows"].sum() == readings.sizes["obs"] > 0
    )
    assert "observations/weather (°C)" in defs["aligned"]
    _, reopened = app.run(defs={"atlas": atlas, "params": query})
    assert reopened["aligned"].equals(defs["aligned"])
    assert reopened["selected"].identical(defs["selected"])


def test_summit_filters_thermal_events_and_reports(app, atlas):
    params = {
        "study": "volcanology",
        "volcano": "kilauea",
        "radius": "25",
        "variable": "fire",
        "snapshot": atlas.snapshot,
    }
    _, defs = app.run(defs={"atlas": atlas, "params": params})
    assert defs["selected"].attrs["unit"] == "MW"
    assert defs["selected"].sizes["obs"] > 0
    assert (defs["selected"].distance_km <= 25).all()
    other = defs["datasets"]
    assert (other["volcanology/earthquake"].distance_km <= 25).all()
    assert set(other["volcanology/reports"].volcano.values) == {"kilauea"}
    assert "--volcano=kilauea" in shlex.split(defs["edit_command"])
    assert "--variable=fire" in shlex.split(defs["edit_command"])
    assert "--radius=25" in shlex.split(defs["edit_command"])


def test_observation_handoff_requires_same_snapshot(app, atlas):
    params = {"study": "earthquake", "snapshot": atlas.snapshot, "row": "0"}
    _, defs = app.run(defs={"atlas": atlas, "params": params})
    assert defs["selected"].identical(atlas.study("earthquake").isel(obs=[0]))
    assert "--row=0" in shlex.split(defs["edit_command"])
    _, stale = app.run(defs={"atlas": atlas, "params": {**params, "snapshot": "old"}})
    assert stale["row"] is None
    assert len(stale["records"]) == atlas.study("earthquake").sizes["obs"]


def test_generic_analysis_can_inspect_all_published_groups(app, atlas):
    _, defs = app.run(defs={"atlas": atlas, "params": {"snapshot": atlas.snapshot}})
    available = defs["available"]
    assert "solar/forecast" in available
    assert {p["group"] for p in atlas.products()} <= set(available)
    tables = context_data(
        atlas, available, datetime(2026, 12, 16), datetime(2026, 12, 17), body="IU.ADK"
    )
    assert tables["stations"].station.values.tolist() == ["IU.ADK"]
    assert tables["solar/forecast"].sizes["day"] == 1
    assert tables["orbits"].sizes["satellite"] == 0
    assert tables["observations/weather"].sizes["obs"] > 0


@pytest.mark.parametrize("port", [None, "", "-1", "0", "65536", "8776@remote.example"])
def test_editor_url_requires_valid_loopback_port(port):
    assert analysis.editor_url(port, {"study": "weather"}) is None


def test_flare_handoff_keeps_linked_report_outside_day(app, atlas):
    params = {
        "study": "space_weather",
        "snapshot": atlas.snapshot,
        "flares": "1",
        "day": "2026-12-09",
        "locations": "region",
        "flare": "20261209T161600-380",
    }
    _, defs = app.run(defs={"atlas": atlas, "params": params})
    flares = defs["datasets"]["solar/flares"]
    assert flares.id.values.tolist() == [params["flare"]]
    assert defs["end"].value == datetime(2026, 12, 10)
    assert defs["datasets"]["solar/regions"].sizes["report"] == 0
    report = defs["sunspot"]
    assert report.id.item() == flares.region.item()
    assert report.time.values[0] == flares.region_time.values[0]
    assert "--flare=" + params["flare"] in shlex.split(defs["edit_command"])
    assert "--locations=region" in shlex.split(defs["edit_command"])


def test_flare_position_sources_partition_visible_peaks(atlas):
    events = atlas.read("solar/flares")
    direct = set(analysis.flare_positions(events, "event").id.values)
    proxies = set(analysis.flare_positions(events, "region").id.values)
    mapped = set(analysis.flare_positions(events, "mapped").id.values)
    assert direct and proxies and direct.isdisjoint(proxies)
    assert direct | proxies == mapped
    assert mapped < set(analysis.flare_positions(events, "all").id.values)
