import runpy
import shlex
from datetime import UTC, datetime, timedelta, timezone
from xml.etree import ElementTree

import icechunk as ic
import numpy as np
import pytest
import xarray as xr
import zarr

from dataviz import analysis
from dataviz.catalog import ROOT, STUDIES
from dataviz.store import Atlas, repository


@pytest.fixture(scope="module")
def app():
    return runpy.run_path(str(ROOT / "notebooks/analysis.py"))["app"]


@pytest.fixture
def atlas(monkeypatch):
    monkeypatch.delenv("DATAVIZ_SNAPSHOT", raising=False)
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
    monkeypatch.setenv("DATAVIZ_STORE", str(tmp_path))
    monkeypatch.delenv("DATAVIZ_SNAPSHOT", raising=False)
    repo = repository()
    first = Atlas(repo).snapshot
    session = repo.writable_session("main")
    zarr.open_group(session.store, mode="a").attrs["revision"] = 2
    latest = session.commit("Advance the branch")
    _, pinned = app.run(defs={"params": {"snapshot": first}})
    _, default = app.run()
    assert pinned["atlas"].snapshot == first
    assert default["atlas"].snapshot == latest
