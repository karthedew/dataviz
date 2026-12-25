"""Models of the bundled continuous study hour, in the example and in the study."""

import json
import runpy
from datetime import UTC, datetime
from functools import cache
from types import SimpleNamespace

import pytest

from constellation_insights.config.catalog import ROOT
from notebooks.phenomenologies.lightning import data, models


@pytest.fixture(scope="module")
def run_model():
    app = runpy.run_path(str(ROOT / "notebooks/examples/lightning_models.py"))["app"]
    _, initial = app.run()

    def run(name, window="24h"):
        _, result = app.run(
            defs={
                "controls": SimpleNamespace(value={"window": window}),
                "model": SimpleNamespace(value=name),
                "models": initial["models"],
                "inspect_all": SimpleNamespace(value=False),
            }
        )
        return result

    return run


def test_screening_measurements_and_redetecting_events_are_distinct(run_model):
    base = run_model("Baseline")
    bright = run_model("Bright flashes")
    redetected = run_model("Bright flash clusters")
    assert bright["active"].identical(redetected["active"])
    assert bright["clusters"].identical(base["clusters"])
    assert len(bright["visible"]) < len(bright["members"])
    assert len(redetected["events"]) < len(bright["events"])
    assert set(redetected["members"].flash_id) <= set(bright["active"].flash_id.values)
    assert redetected["events"].Visible.sum() == len(redetected["members"])


def test_detector_can_change_without_changing_the_measurements(run_model):
    base = run_model("Baseline")
    compact = run_model("Compact clusters")
    assert base["active"].identical(compact["active"])
    assert len(base["events"]) == 12
    assert len(compact["events"]) == 8


def test_empty_catalog_and_missing_coverage_have_distinct_messages(run_model):
    screened = run_model("Top 10% clusters")
    missing = run_model("Baseline", "6h")
    assert screened["events"].empty and screened["active"].sizes["obs"]
    assert "No clusters met" in screened["models_view"].text
    assert missing["source"].sizes["obs"] == 0
    assert "No coverage" in missing["models_view"].text


# The study's own models, as the hosted Lightning notebook resolves them.
DAY = (datetime(2026, 12, 15, 4, tzinfo=UTC), datetime(2026, 12, 16, 4, tzinfo=UTC))
TABLE = {
    "baseline": ("Baseline", 4246, 12, 2917, 2917),
    "bright": ("Bright flashes", 2133, 12, 1456, 2917),
    "compact": ("Compact clusters (15 km)", 4246, 8, 1819, 1819),
    "bright_clusters": ("Bright flash clusters", 2133, 4, 953, 953),
    "top_clusters": ("Top 10% clusters", 427, 0, 0, 0),
}


@pytest.fixture(scope="module")
def snapshot():
    return data.load(ROOT)


@pytest.fixture
def study(snapshot):
    """One session's range, a cache of detections and a count of detector runs."""

    def open_range(start, end):
        source = data.within(snapshot, start, end)
        detector, runs = models.detector(ROOT), []

        @cache
        def detect(cutoff, radius_km):
            runs.append((cutoff, radius_km))
            return detector(models.screen(source.flashes, cutoff), radius_km)

        def resolve(key):
            model = next(m for m in models.MODELS if m.id == key)
            return models.resolve(source, model, detect)

        return SimpleNamespace(source=source, resolve=resolve, runs=runs)

    return open_range


def test_every_model_matches_the_table(study):
    session = study(*DAY)
    assert [m.id for m in models.MODELS] == list(TABLE)
    for key, (title, active, events, visible, members) in TABLE.items():
        result = session.resolve(key)
        assert result.model.title == title
        assert result.active.sizes["obs"] == active
        assert len(result.events) == events
        assert (int(result.events.visible.sum()), len(result.members)) == (
            visible,
            members,
        )
        assert result.covered


def test_a_model_does_not_depend_on_the_one_before(study):
    order = list(TABLE)
    forward, backward = study(*DAY), study(*DAY)
    first = {key: forward.resolve(key) for key in order}
    second = {key: backward.resolve(key) for key in reversed(order)}
    for key in order:
        a, b = first[key], second[key]
        assert a.active.identical(b.active) and a.clusters.identical(b.clusters)
        assert a.events.equals(b.events) and a.members.equals(b.members)
        assert (a.event_run, a.version, a.cutoff) == (b.event_run, b.version, b.cutoff)


def test_measurements_alone_reuse_the_detections(study):
    session = study(*DAY)
    base = session.resolve("baseline")
    bright = session.resolve("bright")
    assert session.runs == [(None, 25)]
    assert bright.clusters is base.clusters and bright.event_run == base.event_run
    assert bright.version != base.version
    session.resolve("baseline")
    assert len(session.runs) == 1
    compact = session.resolve("compact")
    assert compact.active.identical(base.active)
    assert compact.event_run != base.event_run
    assert session.runs[-1] == (None, 15)


def test_screened_detection_uses_only_the_active_flashes(study):
    redetected = study(*DAY).resolve("bright_clusters")
    assert set(redetected.members.flash_id) <= set(redetected.active.flash_id.values)
    assert redetected.events.visible.sum() == len(redetected.members)


def test_no_coverage_is_not_zero_events(study):
    late = study(datetime(2026, 12, 15, 22, tzinfo=UTC), DAY[1])
    for key in TABLE:
        result = late.resolve(key)
        assert not result.covered and result.events.empty
    top = study(*DAY).resolve("top_clusters")
    assert top.covered and top.events.empty and top.active.sizes["obs"] == 427
    # Zero events keep the types of events.
    assert str(top.events.start.dtype) == models.TIME


def test_a_run_is_named_by_its_input_not_by_the_range(study):
    three_days = (datetime(2026, 12, 13, 4, tzinfo=UTC), DAY[1])
    day, longer = (
        study(*DAY).resolve("baseline"),
        study(*three_days).resolve("baseline"),
    )
    assert day.event_run == longer.event_run and day.version == longer.version
    part = study(datetime(2026, 12, 15, 7, 10, tzinfo=UTC), DAY[1]).resolve("baseline")
    assert part.covered and part.event_run != day.event_run


def test_flashes_keep_their_row_in_the_snapshot_as_id(snapshot):
    rows = json.loads((ROOT / "data/storms.json").read_bytes())["records"]
    later = data.within(snapshot, datetime(2026, 12, 15, 7, 30, tzinfo=UTC), DAY[1])
    first = int(later.flashes.flash_id[0])
    assert rows[first]["time"] == f"{later.flashes.time.values[0]}"[:23] + "Z"
    assert len(snapshot.revision) == 12
    # The study window is clipped to the range.
    hour = datetime(2026, 12, 15, 8, tzinfo=UTC)
    assert later.windows == ((hour.replace(minute=30, hour=7), hour),)
