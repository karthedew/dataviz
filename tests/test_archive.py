"""Full-resolution queries, against a small lake built from the real declarations."""

import runpy
from itertools import pairwise
from types import SimpleNamespace

import icechunk as ic
import numpy as np
import pandas as pd
import pytest

from constellation_insights.config import declare
from constellation_insights.config.catalog import ROOT
from constellation_insights.science import analysis
from constellation_insights.storage import archive, contract, lake
from constellation_insights.storage.lake import Lake
from constellation_insights.storage.store import Atlas

DECLS, _ = declare.load(ROOT)
FLASHES, XRS = "noaa_glm/flashes", "noaa_swpc/xrs"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_LAKE", str(tmp_path / "lake"))
    return tmp_path / "lake"


def store(id, **columns):
    """Write rows under a declared dataset, with blanks for the other columns."""
    decl = DECLS.datasets[id]
    n = len(columns["time"])
    given = {}
    for name, column in decl.columns.items():
        kind = contract.column_type(name, column) or "string"
        blank = {"string": "", "bool": False, "float64": np.nan, "int64": 0}
        values = columns.get(name, [blank.get(kind)] * n)
        if kind == "time" and name in columns:
            stamps = pd.DatetimeIndex(values).as_unit("us")
            given[name] = stamps.asi8.astype("int64")
        elif kind == "time":
            given[name] = np.full(n, contract.OPEN)
        else:
            dtype = "T" if kind == "string" else kind
            given[name] = np.array(values, dtype=dtype)
    given["_key"] = contract.key_hash(given, decl.key)
    owner, short = id.split("/")
    lake.write(owner, {short: given}, {short: decl}, meta={})


@pytest.fixture
def stored(home):
    """Two days of flashes on both sides of 180°, and X-rays in two bands."""
    times = pd.date_range("2026-12-14", periods=48, freq="1h")
    store(
        FLASHES,
        time=times,
        platform=["GOES-18", "GOES-19"] * 24,
        lat=[-17.0] * 48,
        lon=[179.5, -179.5, -65.0, 10.0] * 12,
        flash=range(48),
        energy=np.arange(48.0),
    )
    store(
        XRS,
        time=np.repeat(times, 2),
        platform=["GOES-18"] * 96,
        band=["long", "short"] * 48,
        flux=[2e-6, 1e-8] * 48,
    )
    return Lake()


def test_catalog_describes_only_what_was_collected(stored, home):
    found = archive.catalog(stored)
    assert list(found) == [FLASHES, XRS]
    table = archive.describe(found).set_index("Dataset")
    row = table.loc["Lightning flashes"]
    assert (row["Agency"], row["Rows"]) == ("NOAA", 48)
    assert row["From UTC"] == "2026-12-14 00:00"
    assert row["Satellites and networks"] == "GOES-18, GOES-19"
    assert row["Main measurement"] == "Radiant energy (fJ)"
    assert "20 minutes of each hour" in row["Sampling"]
    assert str(home) not in table.to_json()


def test_looking_creates_no_lake(home):
    assert archive.catalog(Lake()) == {}
    assert archive.estimate(Lake(), FLASHES, "2026-12-14", "2026-12-15") == (0, 0.0)
    with pytest.raises(LookupError, match="not been collected"):
        archive.load(Lake(), FLASHES, "2026-12-14", "2026-12-15")
    assert not home.exists()


def test_windows_that_follow_each_other_share_no_row(stored):
    days = ["2026-12-14", "2026-12-15", "2026-12-16"]
    parts = [archive.load(stored, FLASHES, *pair) for pair in pairwise(days)]
    assert [p.sizes["obs"] for p in parts] == [24, 24]
    assert parts[0].time.values[-1] == np.datetime64("2026-12-14T23:00")
    assert "_key" not in parts[0].variables


def test_estimate_agrees_with_load(stored):
    query = {
        "start": "2026-12-14",
        "end": "2026-12-15",
        "platforms": ["GOES-19"],
        "columns": ["energy"],
    }
    rows, megabytes = archive.estimate(stored, FLASHES, **query)
    data = archive.load(stored, FLASHES, **query)
    assert rows == data.sizes["obs"] == 12
    assert megabytes == data.nbytes / 1e6
    assert set(data.variables) == {"time", "platform", "flash", "energy"}
    none = archive.estimate(stored, FLASHES, **query | {"platforms": []})
    assert none == (0, 0.0)


def test_box_spans_the_antimeridian(stored):
    data = archive.load(
        stored, FLASHES, "2026-12-14", "2026-12-16", around=(-17, 179.9, 150)
    )
    assert set(data.lon.values) == {179.5, -179.5}
    assert (
        archive.estimate(
            stored, FLASHES, "2026-12-14", "2026-12-16", around=(-17, 179.9, 150)
        )[0]
        == 24
    )
    with pytest.raises(ValueError, match="lat"):
        archive.load(stored, XRS, "2026-12-14", "2026-12-15", around=(0, 0, 100))


def test_box_holds_the_whole_distance():
    west, south, _, north = archive.box(60, 10, 111.195)
    assert (south, north) == (59, 61)
    assert 10 - west == pytest.approx(1 / np.cos(np.deg2rad(61)))
    assert archive.box(89.9, 0, 100)[::2] == (-180, 180)
    with pytest.raises(ValueError, match="above 0 km"):
        archive.box(0, 0, 0)
    assert archive.reach(0, 179, [1, 0], [-179, 178]) == 240


def test_first_dataset_that_covers_the_event_is_used(stored):
    store(
        "noaa_glm/storm_cases",
        time=["2026-12-01T07:30"],
        platform=["GOES-19"],
        lat=[0.0],
        lon=[0.0],
        energy=[1.0],
    )
    found = archive.catalog(Lake())
    old = ["2026-12-01T07:00Z", "2026-12-01T08:00Z"]
    chosen, start, end = archive.opening(found, "storms", old)
    assert chosen == ["noaa_glm/storm_cases"]
    assert start == pd.Timestamp("2026-12-01T07:30")  # its first row
    assert end == pd.Timestamp("2026-12-01T09:00")
    new = ["2026-12-14T07:00Z", "2026-12-14T08:00Z"]
    assert archive.opening(found, "storms", new)[0] == [FLASHES]
    # Without an event, the newest day of the view's own datasets.
    chosen, start, end = archive.opening(found, "space_weather")
    assert chosen == [XRS]
    assert end - start == pd.Timedelta("1D")
    assert end == pd.Timestamp("2026-12-15T23:01")


def test_gap_says_where_the_rows_begin_and_end(stored):
    info = stored.info(FLASHES)
    assert not archive.gap(info, "2026-12-14", "2026-12-15")
    assert "first row is from 2026-12-14 00:00" in archive.gap(
        info, "2026-12-13", "2026-12-15"
    )
    assert "No rows" in archive.gap(info, "2026-12-01", "2026-12-02")


def test_timeline_keeps_bands_apart(stored):
    window = "2026-12-14", "2026-12-15"
    data = archive.load(stored, XRS, *window)
    assert archive.mixes(data)
    found = archive.series(data)
    assert list(found) == ["long", "short"]
    frame, label = archive.timeline(
        data, *window, "3h", "max", "flux", only=found["long"]
    )
    assert frame["value"].eq(2e-6).all() and frame["count"].eq(3).all()
    assert "X-ray flux" in analysis.chart_svg(frame, label)
    rows, label = archive.timeline(data, *window, "3h", "median")
    assert rows["value"].eq(6).all() and label == "Rows per interval"
    flashes = archive.load(stored, FLASHES, *window)
    assert not archive.mixes(flashes)
    assert next(iter(archive.measurements(flashes))) == "Radiant energy (fJ) · energy"


def test_intervals_suit_the_window():
    assert archive.intervals("2026-12-14", "2026-12-15")[1] == "15 minutes"
    offered, best = archive.intervals("1988-01-01", "2026-12-15")
    assert best == "30 days" and "1 minute" not in offered
    assert archive.intervals("2026-12-14T00:00", "2026-12-14T00:00:20")[1] == "1 minute"


def test_names_are_plain_unless_they_clash():
    ids = [FLASHES, "noaa_glm/granules", "nasa_cmr/granules"]
    assert list(archive.names(ids).values()) == [
        "flashes",
        "noaa_glm_granules",
        "nasa_cmr_granules",
    ]


# The notebook


@pytest.fixture(scope="module")
def app():
    return runpy.run_path(str(ROOT / "notebooks/analysis.py"))["app"]


@pytest.fixture
def atlas(monkeypatch):
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_SNAPSHOT", raising=False)
    return Atlas(ic.Repository.create(ic.in_memory_storage()))


def test_notebook_loads_flashes_around_a_storm_and_its_code_repeats_it(
    app, atlas, home, tmp_path
):
    case = atlas.storms().attrs["storms"][0]
    lat, lon = case["center"]
    times = pd.date_range("2026-12-15T05:30", periods=8, freq="30min")
    store(
        FLASHES,
        time=times,
        platform=["GOES-19"] * 8,
        lat=[lat] * 7 + [lat + 20],
        lon=[lon] * 8,
        flash=range(8),
        energy=np.arange(8.0),
    )
    params = {"study": "storms", "storm": case["id"]}
    _, waiting = app.run(defs={"atlas": atlas, "params": params})
    assert waiting["archive_event"] == case["title"]
    assert waiting["archive_rows"] == 6
    assert "loaded" not in waiting

    pressed = SimpleNamespace(value=True)
    outputs, defs = app.run(
        defs={"atlas": atlas, "params": params, "archive_load": pressed}
    )
    flashes = defs["loaded"]["flashes"]
    assert flashes.energy.values.tolist() == [1, 2, 3, 4, 5, 6]
    assert defs["together"]["flashes"].sum() == 6
    assert defs["archive_timeline"]["count"].sum() == 6
    script = tmp_path / "copied.py"
    script.write_text(defs["archive_code"])
    copied = runpy.run_path(str(script))
    assert copied["flashes"].identical(flashes)
    # Pasted into this notebook, the code must not define a name twice.
    assert not {n for n in copied if not n.startswith("_")} & defs.keys()
    shown = " ".join(str(getattr(o, "text", "")) for o in outputs)
    assert str(home) not in shown + defs["archive_code"]


def test_notebook_refuses_a_query_above_the_limit(app, atlas, stored, monkeypatch):
    monkeypatch.setattr(archive, "LIMIT_MB", 0.0001)
    pressed = SimpleNamespace(value=True)
    _, defs = app.run(
        defs={
            "atlas": atlas,
            "params": {"study": "lightning"},
            "archive_load": pressed,
        }
    )
    assert defs["archive_rows"] == 24
    assert not defs["archive_fits"]
    assert "loaded" not in defs


def test_seven_day_guard_precedes_even_the_size_scan(app, atlas, stored, monkeypatch):
    monkeypatch.setattr(
        archive, "estimate", lambda *a, **kw: pytest.fail("unbounded scan")
    )
    _, defs = app.run(
        defs={
            "atlas": atlas,
            "params": {"study": "lightning"},
            "archive_start": SimpleNamespace(value=pd.Timestamp("2026-12-01")),
            "archive_end": SimpleNamespace(value=pd.Timestamp("2026-12-08T00:01")),
            "archive_lat": SimpleNamespace(value=None),
            "archive_lon": SimpleNamespace(value=None),
            "archive_km": SimpleNamespace(value=None),
        }
    )
    assert "archive_rows" not in defs


def test_notebook_asks_for_the_distance_of_a_place(app, atlas, stored):
    chosen = {
        "archive_start": pd.Timestamp("2026-12-14"),
        "archive_end": pd.Timestamp("2026-12-15"),
        "archive_lat": 10.0,
        "archive_lon": 20.0,
        "archive_km": None,
    }
    place = {name: SimpleNamespace(value=value) for name, value in chosen.items()}
    outputs, defs = app.run(
        defs={"atlas": atlas, "params": {"study": "lightning"}, **place}
    )
    assert "archive_rows" not in defs
    shown = " ".join(str(getattr(o, "text", "")) for o in outputs)
    assert "A place needs a distance" in shown


def test_notebook_without_a_lake_says_how_to_start(app, atlas, home):
    outputs, defs = app.run(defs={"atlas": atlas, "params": {}})
    assert not defs["records"].empty
    assert "archive_code" not in defs
    assert not home.exists()
    shown = " ".join(str(getattr(o, "text", "")) for o in outputs)
    assert "The archive is empty" in shown
