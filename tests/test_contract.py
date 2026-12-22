import json
from dataclasses import replace
from pathlib import Path

import icechunk as ic
import numpy as np
import pytest
import xarray as xr

from constellation_insights.config.declare import Column, Dataset, Grid
from constellation_insights.storage.contract import (
    EPOCH_UNITS,
    OPEN,
    ContractError,
    Reject,
    attributes,
    build,
    check,
    key_hash,
    to_xarray,
    variables,
    wrap_longitude,
)

FIXTURES = Path(__file__).parent / "fixtures"
QUAKES = Dataset(
    id="usgs_quakes/events",
    title="Earthquakes",
    frame="earth",
    key=("id",),
    primary="magnitude",
    license="public domain",
    sampling={"design": "complete"},
    platforms={
        "USGS seismic network": "USGS seismic network",
        "us": "USGS seismic network",
    },
    columns={
        "id": Column(("id",)),
        "time": Column(("time",)),
        "lat": Column(("lat",)),
        "lon": Column(("lon",)),
        "elevation": Column(("depth",), scale=-1000),
        "platform": Column(const="us"),
        "magnitude": Column(("mag",), units="1", name="Magnitude"),
    },
)
ROWS = {
    "id": ["a", "b"],
    "time": ["2026-12-16T00:00:00Z", "2026-12-16T02:03:17.250001+02:00"],
    "lat": [-20.0, 51.8],
    "lon": [-70.0, 176.8],
    "elevation": [8.6, 120],
    "magnitude": ["4.5", "6"],
}
START = 1_797_379_200_000_000  # 2026-12-16 in microseconds


def rows(**changes):
    return build(QUAKES, ROWS | changes)


def declared(decl, **columns):
    """The declaration with some columns replaced, or removed when None."""
    merged = decl.columns | columns
    return replace(decl, columns={k: v for k, v in merged.items() if v is not None})


def opened(decl=QUAKES, batch=ROWS):
    stored, _ = build(decl, batch)
    return to_xarray(stored, variables(decl), attributes(decl))


def problems(ds):
    with pytest.raises(ContractError) as caught:
        check(ds)
    return caught.value.problems


def test_build_returns_stored_columns_in_the_shared_units():
    stored, rejects = rows()
    assert rejects == []
    assert stored["time"].dtype == np.int64
    assert stored["time"].tolist() == [START, START + 197_250_001]
    assert stored["elevation"].tolist() == [-8600, -120_000]
    assert stored["magnitude"].tolist() == [4.5, 6]
    assert set(stored["platform"]) == {"USGS seismic network"}
    assert len(set(stored["_key"].tolist())) == 2


def test_unknown_elevation_stays_unknown():
    stored, rejects = rows(elevation=[None, ""])
    assert np.isnan(stored["elevation"]).all() and rejects == []
    unknown = declared(QUAKES, elevation=Column(missing=True))
    batch = {k: v for k, v in ROWS.items() if k != "elevation"}
    assert np.isnan(build(unknown, batch)[0]["elevation"]).all()


@pytest.mark.parametrize(
    ("changes", "column", "reason"),
    [
        ({"lon": [180.5, 0]}, "lon", "lon outside"),
        ({"lon": [359, 0]}, "lon", "lon outside"),
        ({"lat": [95, 0]}, "lat", "lat outside"),
        ({"lat": [None, 0]}, "lat", "only one of lat and lon"),
        ({"elevation": [8600, 0]}, "elevation", "metres expected"),
        ({"magnitude": ["big", 1]}, "magnitude", "not a valid float64"),
        ({"time": ["yesterday", "2026-12-16"]}, "time", "not a valid time"),
        ({"time": [None, "2026-12-16"]}, "time", "time is missing"),
    ],
)
def test_an_unusable_row_is_set_aside_and_the_others_are_kept(changes, column, reason):
    stored, (reject,) = rows(**changes)
    assert stored["id"].tolist() == ["b"]
    assert (reject.column, reject.rows) == (column, 1)
    assert reason in reject.reason


def test_a_row_without_any_position_is_kept():
    stored, rejects = rows(lat=[None, 1], lon=[None, 1])
    assert np.isnan(stored["lat"][0]) and rejects == []


def test_unknown_platform_codes_are_counted_per_code_and_aliases_resolved():
    decl = replace(
        declared(
            QUAKES,
            platform=Column(("sat",), map={"N20": "NOAA-20"}),
            instrument=Column(const="VIIRS", by_platform={"Aqua": "MODIS"}),
        ),
        platforms={"NOAA-20": "NOAA-20", "Aqua": "Aqua", "AQUA-1": "Aqua"},
    )
    batch = {k: v * 2 for k, v in ROWS.items()} | {
        "platform": ["N20", "H9", "AQUA-1", "H9"]
    }
    stored, rejects = build(decl, batch)
    assert stored["platform"].tolist() == ["NOAA-20", "Aqua"]
    assert stored["instrument"].tolist() == ["VIIRS", "MODIS"]
    assert rejects == [Reject("platform", "unknown or disabled platform", 2, "H9")]


def test_a_row_with_two_faults_is_counted_once():
    _, rejects = rows(lat=[95, 0], lon=[500, 0])
    assert sum(reject.rows for reject in rejects) == 1


def test_times_since_1970_need_a_declared_format():
    numbers = {"time": [1_797_379_200_250, 1_797_379_201_000]}
    with pytest.raises(ContractError, match="set format to one of"):
        rows(**numbers)
    decl = declared(QUAKES, time=Column(("time",), format="ms"))
    stored, _ = build(decl, ROWS | numbers)
    assert stored["time"].tolist() == [START + 250_000, START + 1_000_000]


def test_joined_text_is_read_with_the_declared_format():
    decl = declared(QUAKES, time=Column(("day", "time"), format="%Y-%m-%d%H%M"))
    stored, _ = build(decl, ROWS | {"time": ["2026-12-160005", "2026-12-160010"]})
    assert stored["time"].tolist() == [START + 300_000_000, START + 600_000_000]


def test_an_open_event_has_no_end_and_a_backwards_one_is_set_aside():
    decl = declared(QUAKES, end=Column(("end",)))
    stored, rejects = build(decl, ROWS | {"end": [None, "2026-12-15T00:00:00Z"]})
    assert stored["end"].tolist() == [OPEN]
    assert rejects[0].reason == "end is earlier than time"
    ds = to_xarray(stored, variables(decl), attributes(decl))
    assert np.isnat(ds.end.values).all()


def test_a_number_without_units_is_rejected():
    decl = declared(QUAKES, magnitude=Column(("mag",)))
    with pytest.raises(ContractError, match="magnitude holds .* no units"):
        build(decl, ROWS | {"magnitude": [4.5, 6.0]})
    ds = opened()
    del ds.magnitude.attrs["units"]
    assert problems(ds) == ["magnitude has no units. Use '1' if it is dimensionless"]


def test_text_flags_and_counts_keep_their_type():
    decl = declared(
        QUAKES,
        label=Column(("label",)),
        reviewed=Column(("reviewed",)),
        stations=Column(("n",), type="int64", units="1"),
    )
    extra = {"label": ["x", None], "reviewed": [True, False], "stations": ["3", "4.5"]}
    stored, rejects = build(decl, ROWS | extra)
    assert stored["label"].tolist() == ["x"]
    assert stored["reviewed"].dtype == bool
    assert stored["stations"].dtype == np.int64
    assert rejects[0].reason == "stations is not a valid int64"


def test_a_batch_must_match_its_declaration():
    batch = {k: v for k, v in ROWS.items() if k != "lat"} | {"depth": [1, 2]}
    with pytest.raises(ContractError) as caught:
        build(QUAKES, batch)
    assert caught.value.problems == [
        "column 'depth' is not declared",
        "column 'lat' was not decoded",
    ]


def test_the_date_line_is_stored_as_minus_180():
    stored, rejects = rows(lon=[180, 0])
    assert (stored["lon"].tolist(), rejects) == ([-180, 0], [])


def test_an_empty_batch_is_valid():
    stored, rejects = build(QUAKES, {name: [] for name in ROWS})
    assert len(stored["_key"]) == 0 and rejects == []


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"lat": [95.0, 0.0]}, "lat outside"),
        ({"lon": [180.0, 0.0]}, "lon outside"),
        ({"elevation": [-8.6e6, 0.0]}, "metres expected"),
        ({"lat": [np.nan, 0.0]}, "only one of lat and lon"),
        ({"lat": np.array([1, 2])}, "lat must be float64"),
        ({"platform": np.array(["", "x"], dtype="T")}, "platform contains empty"),
    ],
)
def test_check_rejects_rows_that_would_plot_in_the_wrong_place(changes, error):
    ds = opened()
    for name, values in changes.items():
        ds[name] = ("obs", np.asarray(values), ds[name].attrs)
    assert any(error in problem for problem in problems(ds))


def test_check_lists_everything_that_is_missing():
    ds = opened().drop_vars(["platform", "elevation", "magnitude"])
    ds.attrs["license"] = ""
    assert problems(ds) == [
        "missing attribute license",
        "missing platform",
        "missing elevation",
        "primary column 'magnitude' does not exist",
    ]


def test_solar_and_in_situ_rows_cannot_claim_a_place_on_earth():
    for frame in ("sun", "space"):
        ds = opened()
        ds.attrs["frame"] = frame
        wrong = f"a {frame} rows dataset cannot carry ['elevation', 'lat', 'lon']"
        assert wrong in problems(ds)
    place = {"lat": None, "lon": None, "elevation": None}
    batch = {k: v for k, v in ROWS.items() if k not in place}
    check(opened(replace(declared(QUAKES, **place), frame="space"), batch))
    sun = declared(QUAKES, **place, hg_lat=Column(("y",)), hg_lon=Column(("x",)))
    check(
        opened(replace(sun, frame="sun"), batch | {"hg_lat": [1, 2], "hg_lon": [80, 5]})
    )


def test_a_grid_keeps_totals_and_counts_on_fixed_axes():
    decl = Dataset(
        id="noaa_mirs/water",
        title="Water vapour",
        frame="earth",
        shape="grid",
        grid=Grid((-180, -90, 180, 90), (2, 4)),
        key=("platform", "time"),
        primary="value",
        license="public domain",
        sampling={"design": "partial"},
        platforms={"NOAA-20": "NOAA-20"},
        columns={
            "time": Column(("time",)),
            "platform": Column(("platform",)),
            "value": Column(("value",), units="mm"),
        },
    )
    cells = np.ones((2, 2, 4))
    batch = {
        "time": ["2026-12-16", "2026-12-16"],
        "platform": ["NOAA-20", "N99"],
        "total": cells,
        "count": cells,
    }
    stored, rejects = build(decl, batch)
    assert stored["lat"].tolist() == [-45, 45]
    assert stored["lon"].tolist() == [-135, -45, 45, 135]
    assert stored["total"].shape == (1, 2, 4) and rejects[0].example == "N99"
    ds = to_xarray(stored, variables(decl), attributes(decl))
    assert ds.total.dims == ("time", "lat", "lon")
    assert "missing lat" in problems(ds.drop_vars("lat"))
    with pytest.raises(ContractError, match="the grid needs"):
        build(decl, batch | {"total": np.ones((2, 4, 2))})


def test_only_the_shared_time_encoding_is_accepted():
    ds = opened()
    ds.time.encoding = {"units": "minutes since 2026-12-16", "dtype": "int64"}
    (problem,) = problems(ds)
    assert EPOCH_UNITS in problem and "minutes since 2026-12-16" in problem
    fresh = opened()
    fresh.time.encoding = {}
    assert "time must be stored as int64" in problems(fresh)[0]


def test_appending_finer_timestamps_keeps_every_microsecond():
    """An encoding relative to the first row turned 00:03:17 into 03:17:00."""
    repo = ic.Repository.create(ic.in_memory_storage())
    session = repo.writable_session("main")
    first = opened().isel(obs=[0])
    later = opened().isel(obs=[1])
    first.to_zarr(session.store, group="events", consolidated=False)
    later.to_zarr(session.store, group="events", append_dim="obs", consolidated=False)
    stored = xr.open_zarr(session.store, group="events", consolidated=False).load()
    assert (stored.time.values == opened().time.values).all()
    check(stored)
    raw = xr.open_zarr(
        session.store, group="events", consolidated=False, decode_times=False
    )
    assert raw.time.values.tolist() == [START, START + 197_250_001]
    check(raw.load())


def test_row_keys_are_stable_and_depend_on_the_declared_order():
    columns = {
        "platform": np.array(["ab", "a", "ab"], dtype="T"),
        "code": np.array(["c", "bc", "c"], dtype="T"),
        "lat": np.array([0.0, 1.5, -0.0]),
        "time": np.array([1, 2, 1]),
    }
    names = ["platform", "code", "lat", "time"]
    keys = key_hash(columns, names)
    assert keys.dtype == np.int64
    # Stored keys must match across runs, so this value may never change.
    assert keys[0] == keys[2] == -6545152078133489127
    assert (
        key_hash(columns, ["platform", "code"])[0]
        != key_hash(columns, ["platform", "code"])[1]
    )
    assert (key_hash(columns, names[::-1]) != keys).all()


def test_longitudes_from_any_convention_share_one_range():
    wrapped = wrap_longitude([180, 190, -180, 359.5, 0, -1e-15])
    assert wrapped.tolist()[:5] == [-180, -170, -180, -0.5, 0]
    assert ((wrapped >= -180) & (wrapped < 180)).all()


MARKS = {
    "point": ("x", "y"),
    "line": ("x", "y"),
    "step": ("x", "y"),
    "bar": ("x0", "x1", "y"),
    "range": ("x", "lo", "y", "hi"),
    "span": ("x0", "x1", "y"),
    "band": ("x", "lo", "hi"),
    "heat": ("x0", "x1", "y0", "y1", "value"),
}


def fixture(name):
    return json.loads((FIXTURES / f"{name}.json").read_text())


def test_the_view_fixture_covers_every_mark_and_points_at_real_rows():
    view = fixture("view")
    shown = view["rows"]["shown"]
    assert len(view["rows"]["id"]) == shown
    assert all(len(c["values"]) == shown for c in view["rows"]["columns"].values())
    assert sorted(view["list"]["order"]) == list(range(shown))
    marks = [mark for panel in view["panels"] for mark in panel["marks"]]
    assert len(view["panels"]) == 3 and {m["type"] for m in marks} == MARKS.keys()
    for mark in marks:
        assert len({len(mark[key]) for key in MARKS[mark["type"]]}) == 1
        assert all(0 <= row < shown for row in mark.get("rows", []))
    layers = {layer["type"]: layer for layer in view["map"]["layers"]}
    assert layers.keys() == {"points", "lines", "rings", "raster"}
    rows, cols = layers["raster"]["shape"]
    assert len(layers["raster"]["values"]) == rows * cols
    assert {p["x"]["scale"] for p in view["panels"]} == {"linear", "time"}
    assert {p["y"]["scale"] for p in view["panels"]} == {"linear", "log", "category"}


def test_the_tree_and_overview_fixtures_have_no_dangling_references():
    tree, overview = fixture("tree"), fixture("overview")
    keys = [node["key"] for node in tree["nodes"]]
    assert len(set(keys)) == len(keys)
    linked = {child for node in tree["nodes"] for child in node["children"]}
    assert linked | set(tree["roots"]) == set(keys)
    ids = {satellite["id"] for satellite in overview["satellites"]}
    assert ids == {i for c in overview["constellations"] for i in c["satellites"]}
    for satellite in overview["satellites"]:
        track = satellite["track"]
        assert len(track["lat"]) == len(track["lon"]) == len(track["alt_km"])
