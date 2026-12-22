"""Regional cuts, summit distances and USGS notices on a pinned atlas clock."""

import json
import runpy
from types import SimpleNamespace

import icechunk as ic
import numpy as np
import pytest
import xarray as xr

from constellation_insights.config.catalog import STUDIES, routes
from constellation_insights.science import volcanology
from constellation_insights.storage.store import Atlas, ingest, volcano_reports
from constellation_insights.ui import plots

START = "2026-01-01T00:00:00Z"
END = "2026-01-08T00:00:00Z"
WINDOW = {"start": START, "end": END}
SUMMIT = {"id": "kilauea", "name": "Kīlauea", "lat": 19.421, "lon": -155.287}
OTHER = {"id": "other", "name": "Other", "lat": 0, "lon": 179.9}


def point(label, offset=0, **fields):
    return {
        "time": "2026-01-02T12:00:00Z",
        "label": label,
        "lat": SUMMIT["lat"] + offset,
        "lon": SUMMIT["lon"],
        "value": 2.5,
        **fields,
    }


def feed(name, *rows):
    return {
        "title": name,
        "agency": "Test",
        "variable": "Reading",
        "unit": "MW" if "fire" in name else "M",
        "source_url": "https://example.org",
        "description": name,
        "records": rows,
    }


@pytest.fixture
def notices():
    return {
        **WINDOW,
        "description": "Notices",
        "source_url": "https://example.org/notices",
        "volcanoes": [OTHER.copy(), SUMMIT.copy()],
        "reports": [
            {
                "volcano": "kilauea",
                "time": END,
                "title": "Summit update",
                "url": "https://example.org/2",
            },
            {
                "volcano": "other",
                "time": "2025-12-31T14:00:00-10:00",
                "title": "First bulletin",
                "url": "https://example.org/1",
            },
        ],
    }


@pytest.fixture
def regional():
    return {
        **WINDOW,
        "fire": feed(
            "regional fire",
            point("distant", 0.6),
            point("outer", 0.35),
            point("summit"),
        ),
        "earthquake": feed(
            "regional earthquake",
            point("later", 0.12, depth_km=8, url="https://example.org/b"),
            point("earlier", 0.03, time=START, depth_km=3, url="https://example.org/a"),
        ),
    }


@pytest.fixture
def repo():
    return ic.Repository.create(ic.in_memory_storage())


@pytest.fixture
def source(tmp_path, notices, regional):
    track = {"id": "1", "name": "Test", "positions": [[0, 0, 800]] * 8}
    files = {
        "orbits": {"start": START, "step_seconds": 86400, "satellites": [track]},
        "stations": {"stations": [OTHER]},
        "volcanoes": notices,
        "volcano_events": regional,
        **{f"samples/{s}": feed(s, point("weekly")) for s in STUDIES},
    }
    (tmp_path / "samples").mkdir()
    for key, doc in files.items():
        (tmp_path / f"{key}.json").write_text(json.dumps(doc))
    return tmp_path


@pytest.fixture(scope="module")
def app():
    return runpy.run_path(str(routes()["volcanology"]))["app"]


def test_nearby_crosses_dateline_and_measures_horizontal_distance():
    data = xr.Dataset(
        {"depth_km": ("obs", [40, 5, 1])},
        coords={"lat": ("obs", [0, 0, 0]), "lon": ("obs", [-179.9, 179.9, 179.3])},
    )
    local = volcanology.nearby(data, OTHER, 25)
    np.testing.assert_allclose(local.distance_km, [22.239, 0], atol=0.001)
    assert local.distance_km.attrs["units"] == "km"
    assert local.depth_km.values.tolist() == [40, 5]
    assert "distance_km" not in data
    for radius in (0, -1, 50.01, np.nan):
        with pytest.raises(ValueError):
            volcanology.nearby(data, OTHER, radius)


def test_plot_pins_times_and_keeps_all_rows_for_interactive_radius(repo, source):
    atlas = Atlas(repo, ingest(repo, source))
    model = plots.volcanology(atlas, "other", radius_km=5, window_hours=168).model
    assert model["snapshot"] == atlas.snapshot
    assert model["kind"] == "volcanology"
    spec = model["volcanology"]
    assert (spec["initial"], spec["radius"], spec["hours"]) == ("other", 5, 168)
    assert spec["fullCoverage"] is True
    by_id = {c["id"]: c for c in spec["choices"]}
    assert by_id["other"]["fire"] == by_id["other"]["earthquake"] == []
    assert [r["time"] for r in by_id["other"]["reports"]] == [spec["start"]]
    site = by_id["kilauea"]
    assert [r["time"] for r in site["reports"]] == [spec["end"]]
    assert {r["label"] for r in site["fire"]} == {"outer", "summit"}
    assert max(r["distance_km"] for r in site["fire"]) == pytest.approx(38.92, abs=0.01)
    assert [(r["label"], r["depth_km"], r["url"]) for r in site["earthquake"]] == [
        ("earlier", 3, "https://example.org/a"),
        ("later", 8, "https://example.org/b"),
    ]
    assert atlas.study("fire").label.item() == "weekly"
    for options in ({"volcano": "missing"}, {"radius_km": 30}, {"window_hours": 1}):
        with pytest.raises(ValueError):
            plots.volcanology(atlas, **options)


def test_optional_groups_are_removed_without_changing_pinned_reads(repo, source, app):
    pinned = Atlas(repo, ingest(repo, source))
    assert ingest(repo, source) == pinned.snapshot
    (source / "volcanoes.json").unlink()
    (source / "volcano_events.json").unlink()
    current = Atlas(repo, ingest(repo, source))
    assert current.snapshot != pinned.snapshot
    assert current.volcano_reports() is None
    assert volcanology.sites(current) == []
    for slug in ("fire", "earthquake"):
        xr.testing.assert_identical(
            current.volcano_observations(slug), current.study(slug)
        )
        assert pinned.volcano_observations(slug).attrs["title"] == f"regional {slug}"
    assert pinned.volcano_reports().title.values.tolist() == [
        "First bulletin",
        "Summit update",
    ]
    _, defs = app.run(defs={"atlas": current})
    assert defs["dashboard"].model["volcanology"] is None


def test_partial_coverage_uses_weekly_data_and_flags_incomplete_notices(
    source, repo, notices, regional
):
    notices["reports"] = []
    notices["start"] = "2026-01-02T00:00:00Z"
    regional["end"] = "2026-01-07T00:00:00Z"
    (source / "volcanoes.json").write_text(json.dumps(notices))
    (source / "volcano_events.json").write_text(json.dumps(regional))
    atlas = Atlas(repo, ingest(repo, source))
    spec = plots.volcanology(atlas).model["volcanology"]
    assert not spec["fullCoverage"]
    assert all(not c["reports"] for c in spec["choices"])
    assert spec["initial"] == "kilauea"
    for slug in ("fire", "earthquake"):
        xr.testing.assert_identical(atlas.volcano_observations(slug), atlas.study(slug))


def test_regional_feeds_can_change_independently(repo, source, regional):
    original = Atlas(repo, ingest(repo, source))
    regional["fire"]["records"] = []
    regional["earthquake"]["records"][0]["depth_km"] = 9
    (source / "volcano_events.json").write_text(json.dumps(regional))
    updated = Atlas(repo, ingest(repo, source))
    assert updated.snapshot != original.snapshot
    assert updated.volcano_observations("fire").label.item() == "weekly"
    assert original.volcano_observations("fire").sizes["obs"] == 3
    assert updated.volcano_observations("earthquake").depth_km.values.tolist() == [3, 9]
    assert original.volcano_observations("earthquake").depth_km.values.tolist() == [
        3,
        8,
    ]
    xr.testing.assert_identical(updated.volcano_reports(), original.volcano_reports())


def test_report_rows_exclude_publications_outside_the_displayed_window(notices):
    reports = volcano_reports(notices)
    start, end = reports.time.values.astype("datetime64[ms]").astype(int)
    assert volcanology.report_rows(reports, start + 1, end - 1) == []
    assert [r["title"] for r in volcanology.report_rows(reports, start, end)] == [
        "First bulletin",
        "Summit update",
    ]


@pytest.mark.parametrize(
    ("field", "change"),
    [
        ("volcanoes", {"id": "kilauea"}),
        ("volcanoes", {"lat": -91}),
        ("reports", {"volcano": "unknown"}),
        ("reports", {"url": "file:///private"}),
        ("reports", {"time": "2026-01-08T00:00:01Z"}),
    ],
)
def test_invalid_catalog_or_notice_is_rejected(notices, field, change):
    notices[field][0].update(change)
    with pytest.raises(ValueError):
        volcano_reports(notices)


def test_invalid_regional_data_cannot_partially_publish_new_reports(
    source, repo, notices, regional
):
    before = ingest(repo, source)
    notices["reports"][0]["title"] = "Revised"
    regional["fire"]["records"][0]["time"] = "2026-01-09T00:00:00Z"
    (source / "volcanoes.json").write_text(json.dumps(notices))
    (source / "volcano_events.json").write_text(json.dumps(regional))
    with pytest.raises(ValueError, match="regional"):
        ingest(repo, source)
    assert repo.lookup_branch("main") == before


def test_notebook_defaults_to_kilauea_and_exposes_local_analysis_inputs(
    repo, source, app
):
    atlas = Atlas(repo, ingest(repo, source))
    _, defs = app.run(defs={"atlas": atlas})
    assert defs["dashboard"].model["snapshot"] == atlas.snapshot
    assert defs["summit"] == SUMMIT
    assert defs["radius"].value == 25
    assert defs["thermal"].label.values.tolist() == ["summit"]
    assert defs["earthquakes"].depth_km.values.tolist() == [3, 8]
    assert defs["reports"].title.values.tolist() == ["Summit update"]


def test_notebook_uses_editor_controls_for_the_figure_and_analysis(repo, source, app):
    atlas = Atlas(repo, ingest(repo, source))
    _, defs = app.run(
        defs={
            "atlas": atlas,
            "catalog": volcanology.sites(atlas),
            "volcano": SimpleNamespace(value="other"),
            "radius": SimpleNamespace(value=10),
        }
    )
    spec = defs["dashboard"].model["volcanology"]
    assert (spec["initial"], spec["radius"]) == ("other", 10)
    assert defs["summit"] == OTHER
    assert defs["thermal"].sizes["obs"] == defs["earthquakes"].sizes["obs"] == 0
    assert defs["reports"].title.values.tolist() == ["First bulletin"]
