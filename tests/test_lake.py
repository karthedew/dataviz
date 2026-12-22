import json
import shutil
import threading
from dataclasses import replace as changed
from datetime import UTC, datetime, timedelta

import icechunk as ic
import numpy as np
import pytest
import xarray as xr

from constellation_insights.config.declare import Column, Dataset, Grid
from constellation_insights.storage import lake
from constellation_insights.storage.contract import ContractError, build, check

QUAKES = Dataset(
    id="usgs_quakes/events",
    title="Earthquakes",
    frame="earth",
    key=("id",),
    version="updated",
    primary="magnitude",
    license="public domain",
    sampling={"design": "complete"},
    platforms={"USGS seismic network": "USGS seismic network"},
    columns={
        "id": Column(("id",)),
        "time": Column(("time",)),
        "updated": Column(("updated",), type="time"),
        "lat": Column(("lat",)),
        "lon": Column(("lon",)),
        "elevation": Column(missing=True),
        "platform": Column(const="USGS seismic network"),
        "magnitude": Column(("mag",), units="1"),
        "place": Column(("place",)),
    },
)
SPELLS = Dataset(
    id="derived/spells",
    title="Spells",
    frame="space",
    key=("platform", "time"),
    primary="lowest",
    license="public domain",
    sampling={"design": "complete"},
    platforms={"GOES-18": "GOES-18", "GOES-19": "GOES-19"},
    columns={
        "time": Column(("time",)),
        "end": Column(("end",)),
        "platform": Column(("platform",)),
        "instrument": Column(("instrument",)),
        "lowest": Column(("lowest",), units="degC"),
    },
)
WATER = Dataset(
    id="noaa_abi/water",
    title="Precipitable water",
    frame="earth",
    shape="grid",
    grid=Grid((-180, -90, 180, 90), (2, 3)),
    key=("platform", "time"),
    primary="value",
    license="public domain",
    sampling={"design": "partial"},
    platforms={"GOES-18": "GOES-18", "GOES-19": "GOES-19"},
    columns={
        "time": Column(("time",)),
        "platform": Column(("platform",)),
        "value": Column(("value",), units="mm"),
    },
)
NOON = "2026-12-16T12:00:00"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_LAKE", str(tmp_path / "lake"))
    return tmp_path / "lake"


def quakes(*events, decl=QUAKES):
    """Stored rows from (id, time, updated, magnitude)."""
    ids, times, updated, magnitudes = zip(*events) if events else ((),) * 4
    n = len(ids)
    batch = {"id": ids, "time": times, "updated": updated, "magnitude": magnitudes}
    batch |= {"lat": [0.0] * n, "lon": [0.0] * n, "place": ["sea"] * n}
    return build(decl, {k: list(v) for k, v in batch.items()})[0]


def many(n, day="2026-12-16", prefix="q"):
    start = np.datetime64(day, "us")
    times = start + np.arange(n) * np.timedelta64(1, "s")
    return quakes(*((f"{prefix}{i}", str(t), NOON, 5.0) for i, t in enumerate(times)))


def store(rows, decl=QUAKES, **meta):
    return lake.write("usgs_quakes", {"events": rows}, {"events": decl}, meta=meta)


def events(**options):
    return lake.Lake().read("usgs_quakes/events", **options)


def spells(*rows):
    names = ("time", "end", "platform", "instrument", "lowest")
    columns = zip(*rows) if rows else [()] * 5
    return build(SPELLS, dict(zip(names, map(list, columns))))[0]


def publish(partitions, decl=SPELLS):
    return lake.replace("derived.spells", "spells", partitions, decl, meta={})


def repository(home, owner="usgs_quakes"):
    return ic.Repository.open(ic.local_filesystem_storage(str(home / owner)))


def history(home):
    return list(repository(home).ancestry(branch="main"))


def test_reading_returns_the_rows_by_time_under_the_shared_contract():
    store(
        quakes(
            ("b", "2026-12-16T09:00:00.000001", NOON, 5.5),
            ("a", "2026-12-15T23:00", NOON, 4.5),
            ("c", "2026-12-16T01:00", NOON, 6.5),
        )
    )
    ds = events()
    check(ds)
    assert ds["id"].values.tolist() == ["a", "c", "b"]
    assert ds["time"].values[-1] == np.datetime64("2026-12-16T09:00:00.000001")
    assert ds["magnitude"].attrs["units"] == "1"
    assert np.isnan(ds["elevation"]).all()


def test_an_identical_rerun_commits_nothing(home):
    first = store(many(50))
    before = len(history(home))
    again = store(many(50))
    assert (first.added, first.revised) == (50, 0)
    assert first.changed == {"usgs_quakes/events": ("2026-12-16",)}
    assert again == lake.WriteResult("usgs_quakes", None)
    assert len(history(home)) == before


def test_revised_rows_are_updated_in_place():
    rows = many(5000)
    store(rows)
    # On both sides of a chunk boundary, with text among the changes.
    revised = {name: values[4091:4101].copy() for name, values in rows.items()}
    revised["magnitude"] += 1
    revised["place"][:] = "land"
    result = store(revised)
    assert (result.added, result.revised) == (0, 10)
    ds = events()
    assert ds.sizes["obs"] == 5000
    changed_rows = np.flatnonzero(ds["magnitude"] == 6)
    assert changed_rows.tolist() == list(range(4091, 4101))
    assert np.flatnonzero(ds["place"] == "land").tolist() == changed_rows.tolist()


def test_a_late_row_lands_in_its_own_day():
    store(many(20))
    result = store(quakes(("late", "2026-12-14T03:00", NOON, 4.0)))
    assert (result.added, result.revised) == (1, 0)
    assert result.changed == {"usgs_quakes/events": ("2026-12-14",)}
    assert events()["id"].values[0] == "late"


def test_an_older_version_does_not_overwrite_a_newer_one():
    store(quakes(("a", NOON, "2026-12-16T15:00", 5.0)))
    assert store(quakes(("a", NOON, "2026-12-16T14:00", 4.0))).snapshot is None
    # A version that is not known is older than any other.
    assert store(quakes(("a", NOON, None, 4.0))).snapshot is None
    assert events()["magnitude"].values.tolist() == [5.0]
    assert store(quakes(("a", NOON, "2026-12-16T16:00", 6.0))).revised == 1
    assert events()["magnitude"].values.tolist() == [6.0]


def test_repeated_keys_in_one_batch_keep_the_highest_version():
    result = store(
        quakes(
            ("a", NOON, "2026-12-16T15:00", 5.0),
            ("a", NOON, "2026-12-16T13:00", 4.0),
            ("b", NOON, None, 3.0),
        )
    )
    assert result.added == 2
    assert events()["magnitude"].values.tolist() == [5.0, 3.0]


def test_a_time_revised_across_midnight_moves_the_row():
    store(
        quakes(
            ("a", "2026-12-15T23:59:59", "2026-12-16T01:00", 5.0),
            ("b", "2026-12-15T10:00", "2026-12-16T01:00", 4.0),
        )
    )
    result = store(quakes(("a", "2026-12-16T00:00:01", "2026-12-16T02:00", 5.1)))
    assert (result.added, result.revised) == (0, 1)
    assert result.changed == {"usgs_quakes/events": ("2026-12-15", "2026-12-16")}
    ds = events()
    assert ds["id"].values.tolist() == ["b", "a"]
    assert lake.Lake().info("usgs_quakes/events").rows == 2
    # The earlier position arriving again does not bring the old row back.
    stale = quakes(("a", "2026-12-15T23:59:59", "2026-12-16T01:00", 5.0))
    assert store(stale).snapshot is None


def test_a_new_column_reads_as_missing_in_older_rows():
    store(quakes(("a", "2026-12-14", NOON, 5.0), ("b", "2026-12-16", NOON, 5.0)))
    extra = {
        "depth": Column(("depth",), units="km"),
        "status": Column(("status",)),
        "reviewed": Column(("reviewed",), type="time"),
    }
    wider = changed(QUAKES, columns=QUAKES.columns | extra)
    batch = {
        "id": ["c"],
        "time": ["2026-12-16T01:00"],
        "updated": [NOON],
        "lat": [0],
        "lon": [0],
        "magnitude": [5],
        "place": ["sea"],
        "depth": [10],
        "status": ["reviewed"],
        "reviewed": [NOON],
    }
    assert store(build(wider, batch)[0], wider).added == 1
    ds = events()
    check(ds)
    assert ds["depth"].values.tolist()[2] == 10 and np.isnan(ds["depth"][:2]).all()
    assert ds["status"].values.tolist() == ["", "", "reviewed"]
    assert np.isnat(ds["reviewed"].values).tolist() == [True, True, False]
    # The older day still has no such column, whatever the window.
    assert np.isnan(events(end="2026-12-15")["depth"].values).tolist() == [True]


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"magnitude": Column(("mag",), units="dB")}, "float64 in dB"),
        ({"magnitude": Column(("mag",), units="1", type="int64")}, "now int64"),
        ({"place": None}, "'place' is gone"),
        ({"n": Column(const=1, units="1", type="int64")}, "new column 'n'"),
    ],
)
def test_a_declaration_that_would_falsify_stored_rows_is_refused(home, change, problem):
    store(quakes(("a", NOON, NOON, 5.0)))
    columns = {k: v for k, v in (QUAKES.columns | change).items() if v is not None}
    decl = changed(QUAKES, columns=columns)
    batch = {"id": ["b"], "time": [NOON], "updated": [NOON], "lat": [0], "lon": [0]}
    batch |= {"magnitude": [5], "place": ["sea"]}
    batch = {k: v for k, v in batch.items() if k in columns}
    commits = len(history(home))
    with pytest.raises(lake.LakeError, match="sources/usgs_quakes/source.toml") as e:
        store(build(decl, batch)[0], decl)
    assert problem in str(e.value)
    assert len(history(home)) == commits


def test_a_different_key_or_partition_is_refused():
    store(quakes(("a", NOON, NOON, 5.0)))
    for decl in (
        changed(QUAKES, key=("id", "time")),
        changed(QUAKES, partition="month"),
    ):
        with pytest.raises(lake.LakeError, match="does not fit"):
            store(quakes(("b", NOON, NOON, 5.0), decl=decl), decl)


def test_one_bad_dataset_keeps_the_whole_batch_out(home):
    store(many(3))
    bad = quakes(("z", NOON, NOON, 5.0)) | {"lon": np.array([500.0])}
    other = changed(QUAKES, id="usgs_quakes/other")
    with pytest.raises(ContractError):
        lake.write(
            "usgs_quakes",
            {"events": quakes(("new", NOON, NOON, 5.0)), "other": bad},
            {"events": QUAKES, "other": other},
            meta={},
        )
    assert events().sizes["obs"] == 3


def test_no_rows_is_recorded_once_and_is_not_the_same_as_never_collected():
    assert lake.Lake().info("usgs_quakes/events") is None
    assert store(quakes()).snapshot
    assert store(quakes()).snapshot is None
    info = lake.Lake().info("usgs_quakes/events")
    assert (info.rows, info.first, info.platforms) == (0, None, {})
    assert events().sizes["obs"] == 0
    assert store(many(2)).added == 2


def test_windows_include_both_ends_and_accept_offsets():
    store(many(10))
    start = np.datetime64("2026-12-16T00:00:02")
    end = datetime.fromisoformat("2026-12-16T01:00:05+01:00")
    assert events(start=start, end=end).sizes["obs"] == 4
    last = lake.Lake().info("usgs_quakes/events").last
    assert events(start=last, end=last)["id"].values.tolist() == ["q9"]
    empty = events(start="2027-01-01")
    check(empty)
    assert empty.sizes["obs"] == 0


def test_where_triples_all_have_to_hold():
    publish(
        {
            "2026-12-16": spells(
                ("2026-12-16T01:00", None, "GOES-18", "ABI", -5.0),
                ("2026-12-16T02:00", "2026-12-16T04:00", "GOES-18", "ABI", None),
                ("2026-12-16T03:00", "2026-12-16T09:00", "GOES-19", "GLM", -20.0),
            )
        }
    )

    def lowest(*where, **options):
        ds = lake.Lake().read("derived/spells", where=where, **options)
        return ds["lowest"].values.tolist()

    assert lowest(["lowest", "<=", -10]) == [-20.0]
    assert lowest(["platform", "in", ["GOES-19", "GOES-17"]]) == [-20.0]
    assert lowest(["platform", "==", "GOES-18"], ["lowest", ">", -10]) == [-5.0]
    # A spell that is still open has not ended before anything.
    assert lowest(["end", "<", "2026-12-16T05:00"], ["lowest", "<", 0]) == []
    assert lowest(["end", ">=", "2026-12-16T09:00"], columns=["lowest"]) == [-20.0]
    with pytest.raises(ValueError, match="did you mean 'lowest'"):
        lowest(["lowst", "<", 0])
    with pytest.raises(ValueError, match="not an operator"):
        lowest(["lowest", "=<", 0])


def test_columns_limit_the_result():
    store(many(3))
    assert set(events(columns=["magnitude"]).variables) == {"time", "magnitude"}
    with pytest.raises(ValueError, match="did you mean 'magnitude'"):
        events(columns=["magnitud"])


def test_info_counts_each_platform_and_its_instruments(home):
    publish(
        {
            "2026-12-15": spells(
                ("2026-12-15T01:00", None, "GOES-18", "ABI", 1.0),
                ("2026-12-15T02:00", None, "GOES-18", "GLM", 1.0),
            ),
            "2026-12-16": spells(
                ("2026-12-16T01:00", None, "GOES-18", "ABI", 1.0),
                ("2026-12-16T03:00", None, "GOES-19", "", 1.0),
            ),
        }
    )
    info = lake.Lake().info("derived/spells")
    assert info.rows == 4
    assert info.first == datetime(2026, 12, 15, 1, tzinfo=UTC)
    assert info.last == datetime(2026, 12, 16, 3, tzinfo=UTC)
    assert info.sampling == {"design": "complete"}
    assert info.platforms["GOES-18"] == {
        "rows": 3,
        "first": datetime(2026, 12, 15, 1, tzinfo=UTC),
        "last": datetime(2026, 12, 16, 1, tzinfo=UTC),
        "instruments": ["ABI", "GLM"],
    }
    assert info.platforms["GOES-19"]["instruments"] == []


def test_the_commit_records_the_run_and_the_counts(home):
    result = store(many(4), run="r1", quarantined=2)
    latest = history(home)[0]
    assert latest.id == result.snapshot
    counts = {"quarantined": 2, "added": 4, "revised": 0, "removed": 0}
    assert latest.metadata == {"run": "r1", **counts}


@pytest.mark.parametrize("lost", [(), ("repo",), ("repo", "transactions")])
def test_a_repository_whose_creation_was_interrupted_is_usable(home, lost):
    folder = home / "usgs_quakes"
    ic.Repository.create(ic.local_filesystem_storage(str(folder)))
    for name in lost:
        path = folder / name
        path.unlink() if path.is_file() else shutil.rmtree(path)
    reader = lake.Lake()
    assert reader.info("usgs_quakes/events") is None
    assert not lake.seen("usgs_quakes", "events", datetime(2026, 12, 1, tzinfo=UTC))
    now = datetime(2026, 12, 16, tzinfo=UTC)
    lake.maintain("usgs_quakes", {"events": QUAKES}, now)
    store(many(2))
    assert lake.Lake().info("usgs_quakes/events").rows == 2


def test_a_damaged_repository_is_not_replaced(home):
    store(many(2))
    (home / "usgs_quakes/repo").unlink()
    with pytest.raises(ic.IcechunkError):
        store(many(3))
    assert len(list((home / "usgs_quakes/snapshots").iterdir())) > 1


def test_a_whole_feed_removes_what_it_no_longer_lists():
    late = "2026-12-16T18:00:00"

    def whole(*rows):
        batch = {"events": quakes(*rows)}
        decls = {"events": QUAKES}
        return lake.write("usgs_quakes", batch, decls, meta={}, whole=["events"])

    store(
        quakes(
            ("older", "2026-11-30", NOON, 5.0),
            ("first", "2026-12-10", NOON, 5.0),
            ("renamed", "2026-12-12", NOON, 5.0),
            ("new", "2026-12-16", late, 5.0),
        )
    )
    # An outdated copy of the feed does not know the newest event yet.
    listed = ("first", "2026-12-10", NOON, 5.0), ("us1", "2026-12-12", NOON, 5.1)
    result = whole(*listed)
    assert (result.added, result.removed) == (1, 1)
    assert events()["id"].values.tolist() == ["older", "first", "us1", "new"]
    assert whole(*listed).snapshot is None


def test_a_partition_opens_in_plain_xarray(home):
    store(many(4))
    session = repository(home).readonly_session("main")
    ds = xr.open_zarr(session.store, group="events/2026-12-16", consolidated=False)
    assert ds["time"].values[1] == np.datetime64("2026-12-16T00:00:01")
    assert ds["place"].values.tolist() == ["sea"] * 4


def test_replace_makes_partitions_hold_exactly_the_given_rows():
    a = ("2026-12-15T01:00", None, "GOES-18", "ABI", 1.0)
    b = ("2026-12-15T02:00", None, "GOES-18", "ABI", 2.0)
    c = ("2026-12-16T01:00", None, "GOES-18", "ABI", 3.0)
    publish({"2026-12-15": spells(a, b), "2026-12-16": spells(c)})
    assert publish({"2026-12-15": spells(a, b)}).snapshot is None

    ended = (*b[:1], "2026-12-15T05:00", *b[2:])
    result = publish({"2026-12-15": spells(ended)})
    assert (result.added, result.revised) == (0, 1)
    assert result.changed == {"derived/spells": ("2026-12-15",)}
    ds = lake.Lake().read("derived/spells")
    assert ds["lowest"].values.tolist() == [2.0, 3.0]

    assert publish({"2026-12-15": spells()}).changed == {
        "derived/spells": ("2026-12-15",)
    }
    assert lake.Lake().info("derived/spells").rows == 1
    with pytest.raises(lake.LakeError, match="given rows of"):
        publish({"2026-12-15": spells(c)})


def test_a_product_may_change_its_columns_only_as_a_whole():
    a = ("2026-12-15T01:00", None, "GOES-18", "ABI", 1.0)
    c = ("2026-12-16T01:00", None, "GOES-18", "ABI", 3.0)
    publish({"2026-12-15": spells(a), "2026-12-16": spells(c)})
    kelvin = Column(("lowest",), units="K")
    decl = changed(SPELLS, columns=SPELLS.columns | {"lowest": kelvin})
    with pytest.raises(lake.LakeError, match="algorithms/spells/algorithm.toml"):
        publish({"2026-12-15": spells(a)}, decl)
    result = publish({"2026-12-15": spells(), "2026-12-16": spells(c)}, decl)
    assert result.changed == {"derived/spells": ("2026-12-15", "2026-12-16")}
    assert lake.Lake().read("derived/spells")["lowest"].attrs["units"] == "K"


def water(time, platform, total, count, decl=WATER):
    shape = (1, 2, 3)
    batch = {"time": [time], "platform": [platform]}
    batch |= {"total": np.full(shape, total), "count": np.full(shape, count)}
    batch["count"][0, 0, 0] = 0
    return build(decl, batch)[0]


def test_grids_divide_on_read_and_replace_whole_slices():
    def add(*slice_):
        rows = water(*slice_)
        return lake.write("noaa_abi", {"water": rows}, {"water": WATER}, meta={})

    add("2026-12-16T01:00", "GOES-19", 30.0, 2)
    add("2026-12-16T00:00", "GOES-18", 10.0, 1)
    assert add("2026-12-16T01:00", "GOES-19", 30.0, 2).snapshot is None
    again = add("2026-12-16T01:00", "GOES-19", 60.0, 3)
    assert (again.added, again.revised) == (0, 1)

    ds = lake.Lake().read("noaa_abi/water")
    check(ds)
    assert ds["value"].dims == ("time", "lat", "lon")
    assert ds["value"].values[:, 1, 1].tolist() == [10.0, 20.0]
    assert np.isnan(ds["value"].values[:, 0, 0]).all()
    assert ds["platform"].values.tolist() == ["GOES-18", "GOES-19"]
    assert lake.Lake().info("noaa_abi/water").platforms["GOES-19"]["rows"] == 1

    moved = changed(WATER, grid=Grid((-180, -45, 180, 45), (2, 3)))
    rows = water("2026-12-17", "GOES-18", 1.0, 1, decl=moved)
    with pytest.raises(lake.LakeError, match="other lat cells"):
        lake.write("noaa_abi", {"water": rows}, {"water": moved}, meta={})


def test_undeclared_reads_name_the_line_to_write():
    store(many(1))
    reader = lake.Lake(allow={"noaa_glm/flashes"})
    expected = 'reads = ["noaa_glm/flashes", "usgs_quakes/events"]'
    for attempt in (reader.read, reader.info, reader.at({}).read):
        with pytest.raises(lake.UndeclaredRead) as caught:
            attempt("usgs_quakes/events")
        assert expected in str(caught.value)
    allowed = lake.Lake(allow={"usgs_quakes/events"})
    assert allowed.read("usgs_quakes/events").sizes["obs"] == 1


def test_a_lake_stays_at_the_snapshot_it_opened():
    first = store(many(2)).snapshot
    reader = lake.Lake()
    assert reader.pins == {}
    reader.info("usgs_quakes/events")
    second = store(many(5)).snapshot
    assert reader.read("usgs_quakes/events").sizes["obs"] == 2
    assert reader.pins == {"usgs_quakes": first}
    assert events().sizes["obs"] == 5
    assert reader.at({"usgs_quakes": second}).read("usgs_quakes/events").sizes == {
        "obs": 5
    }


def test_unknown_data_snapshots_and_owners_are_told_apart(home):
    with pytest.raises(lake.NotCollected, match="usgs_quakes/events"):
        events()
    assert not (home / "usgs_quakes").exists()
    store(many(1))
    with pytest.raises(lake.NotCollected):
        lake.Lake().read("usgs_quakes/nothing")
    for snapshot in ("0" * 20, "nonsense", ""):
        pins = {"usgs_quakes": snapshot}
        with pytest.raises(lake.SnapshotGone):
            lake.Lake(pins=pins).read("usgs_quakes/events")
        with pytest.raises(lake.SnapshotGone):
            lake.tag(pins, "copy")
    with pytest.raises(ValueError, match="not a source or product"):
        lake.tag({"../atlas": "0" * 20}, "copy")


def test_seen_lists_the_objects_of_recent_granules():
    ledger = changed(
        SPELLS,
        id="noaa_glm/granules",
        key=("platform", "object"),
        columns=SPELLS.columns | {"object": Column(("object",))},
    )
    batch = {
        "time": ["2026-12-15T23:59:40", "2026-12-16T00:00:00"],
        "end": [None, None],
        "platform": ["GOES-18", "GOES-19"],
        "instrument": ["GLM", "GLM"],
        "lowest": [0, 0],
        "object": ["a.nc", "b.nc"],
    }
    since = datetime(2026, 12, 16, tzinfo=UTC)
    assert lake.seen("noaa_glm", "granules", since) == set()
    rows = build(ledger, batch)[0]
    lake.write("noaa_glm", {"granules": rows}, {"granules": ledger}, meta={})
    assert lake.seen("noaa_glm", "granules", since) == {"b.nc"}
    assert len(lake.seen("noaa_glm", "granules", since - timedelta(days=1))) == 2


def test_simultaneous_writers_all_land():
    def add(i):
        store(quakes((f"w{i}", f"2026-12-16T0{i}:00", NOON, 5.0)))

    threads = [threading.Thread(target=add, args=(i,)) for i in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert events().sizes["obs"] == 8


def maintain(days, **changes):
    """Run the nightly job as if `days` had passed since the commits."""
    decl = changed(QUAKES, **changes)
    now = datetime.now(UTC) + timedelta(days=days)
    return lake.maintain("usgs_quakes", {"events": decl}, now)


def size(folder):
    return sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())


def test_maintain_keeps_pinned_and_tagged_snapshots_and_forgets_the_rest(home):
    pinned = store(many(1)).snapshot
    lost = store(many(2)).snapshot
    store(many(3))
    reader = lake.Lake(pins={"usgs_quakes": pinned})
    lake.tag(reader.pins | {"usgs_quakes": pinned}, "copy-1")
    lake.tag({"usgs_quakes": pinned}, "copy-1")  # opening the copy again
    running = lake.Lake()
    running.info("usgs_quakes/events")

    # Two days have not passed, so nothing may go.
    assert maintain(1)["expired"] == 0
    assert lake.Lake(pins={"usgs_quakes": lost}).info("usgs_quakes/events").rows == 2

    report = maintain(3)
    assert report["expired"] > 0
    assert running.read("usgs_quakes/events").sizes["obs"] == 3
    assert reader.read("usgs_quakes/events").sizes["obs"] == 1
    with pytest.raises(lake.SnapshotGone, match="usgs_quakes no longer holds"):
        lake.Lake(pins={"usgs_quakes": lost}).read("usgs_quakes/events")
    assert store(many(4)).added == 1


def test_a_reader_keeps_reading_while_maintain_runs():
    snapshot = store(many(3)).snapshot
    for n in range(4, 30):
        store(many(n))
    done = threading.Event()
    counts = set()

    def read():
        while not done.is_set():
            pinned = lake.Lake(pins={"usgs_quakes": snapshot})
            counts.add(pinned.read("usgs_quakes/events").sizes["obs"])

    thread = threading.Thread(target=read)
    thread.start()
    # As in a nightly run: the pinned snapshot is younger than the cutoff.
    reports = [maintain(days) for days in (0, 1, 1)]
    done.set()
    thread.join()
    assert counts == {3}
    assert sum(report["overwritten"] for report in reports) > 0


def test_expired_partitions_are_dropped_and_their_bytes_come_back(home):
    old = datetime.now(UTC) - timedelta(days=100)
    recent = datetime.now(UTC) - timedelta(days=5)
    rng = np.random.default_rng(0)
    for when in (old, recent):
        rows = many(4000, day=f"{when:%Y-%m-%d}", prefix=f"{when:%m%d}-")
        rows["magnitude"] = rng.random(4000)
        store(rows)
    before = size(home / "usgs_quakes" / "chunks")
    report = maintain(3, keep=timedelta(days=90))
    assert report["dropped"] == [f"usgs_quakes/events/{old:%Y-%m-%d}"]
    assert report["freed_bytes"] > 0
    assert size(home / "usgs_quakes" / "chunks") < 0.6 * before
    info = lake.Lake().info("usgs_quakes/events")
    assert info.rows == 4000 and info.first > recent - timedelta(days=1)
    assert maintain(3, keep=timedelta(days=90))["dropped"] == []

    assert len(maintain(90, keep=timedelta(days=90))["dropped"]) == 1
    assert lake.Lake().info("usgs_quakes/events").rows == 0
    assert events().sizes["obs"] == 0


def test_only_generated_daily_tags_older_than_one_year_expire(home):
    store(many(1))
    repo = repository(home)
    snapshot = repo.lookup_branch("main")
    for tag in (
        "daily-2025-12-15",
        "daily-2025-12-16",
        "daily-2024-12-01-copy",
        "copy",
    ):
        repo.create_tag(tag, snapshot)
    now = datetime(2026, 12, 16, tzinfo=UTC)
    for _ in range(2):
        lake.maintain("usgs_quakes", {"events": QUAKES}, now)
    assert repo.list_tags() == {
        "daily-2025-12-16",
        "daily-2024-12-01-copy",
        "copy",
        "daily-2026-12-16",
    }
    assert events().sizes["obs"] == 1


@pytest.mark.parametrize("partition", ["month", "day"])
def test_rolling_window_trims_a_mixed_partition_without_losing_the_cutoff(
    home, partition
):
    now = datetime(2026, 12, 16, 12, tzinfo=UTC)
    decl = changed(QUAKES, partition=partition, keep=timedelta(days=365))
    rows = quakes(
        ("old", "2025-11-30T00:00:00", NOON, 1.0),
        ("before", "2025-12-16T11:59:59.999999", NOON, 2.0),
        ("edge", "2025-12-16T12:00:00", NOON, 3.0),
        ("after", "2025-12-16T12:00:00.000001", NOON, 4.0),
    )
    snapshot = store(rows, decl).snapshot
    repo = repository(home)
    preview = lake.maintain("usgs_quakes", {"events": decl}, now, dry_run=True)
    assert repo.lookup_branch("main") == snapshot and not repo.list_tags()
    assert len(preview["dropped"]) == 1
    assert list(preview["trimmed_rows"].values()) == [1]
    assert events().sizes["obs"] == 4
    report = lake.maintain("usgs_quakes", {"events": decl}, now)
    assert report.items() >= preview.items()
    assert events().id.values.tolist() == ["edge", "after"]
    assert lake.Lake().info("usgs_quakes/events").rows == 2
    again = lake.maintain("usgs_quakes", {"events": decl}, now)
    assert not again["dropped"] and not again["trimmed_rows"]


def test_replaced_repository_files_do_not_pile_up(home):
    for n in range(1, 61):
        store(many(n))
    copies = home / "usgs_quakes" / "overwritten"
    assert len(list(copies.iterdir())) >= 60
    maintain(2)
    cutoff = datetime.now(UTC).timestamp() - 60
    # Only what this run itself replaced is left, and that goes the next day.
    assert len(list(copies.iterdir())) < 10
    assert all(path.stat().st_mtime > cutoff for path in copies.iterdir())
    assert events().sizes["obs"] == 60
    assert store(many(61)).added == 1


def test_maintaining_a_source_that_never_ran_does_nothing(home):
    assert maintain(0) == {}
    assert not (home / "usgs_quakes").exists()


def test_stored_attributes_are_plain_json(home):
    store(many(2))
    attrs = lake.Lake().info("usgs_quakes/events").attrs
    assert attrs["Conventions"] == "CF-1.11" and attrs["key"] == ["id"]
    assert json.loads(attrs["platforms"])["USGS seismic network"]["rows"] == 2
