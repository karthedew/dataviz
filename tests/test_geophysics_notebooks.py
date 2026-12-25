"""Restored studies keep source identity, regional cuts and UTC publication bounds."""

import runpy
from pathlib import Path

import pandas as pd
import pytest
from marimo._ast.app import InternalApp
from marimo._runtime.dataflow import transitive_closure

from constellation_insights.ui import layout
from notebooks.phenomenologies.earthquake import catalog
from notebooks.phenomenologies.earthquake import data as earthquake_data
from notebooks.phenomenologies.volcanology import data as volcano_data
from notebooks.phenomenologies.volcanology import regional

ROOT = Path(__file__).resolve().parents[1]
START = pd.Timestamp("2026-12-09T04:00Z")
END = pd.Timestamp("2026-12-16T04:00Z")


def test_earthquake_filter_preserves_provider_ids_and_excludes_interval_end():
    week = earthquake_data.load()
    first, next_event = week.rows.iloc[:2].itertuples(index=False)
    selected = earthquake_data.within(week, first.time, next_event.time)
    assert selected.rows.id.tolist() == [first.id]
    assert selected.rows.iloc[0].url.endswith("/" + first.id)
    strong = earthquake_data.within(week, START, END, strong=True)
    assert not strong.rows.empty and (strong.rows.value >= 5).all()
    assert set(strong.rows.id) <= set(week.rows.id)
    assert len(week.rows) > len(strong.rows)
    assert len(catalog.story(strong.rows)) == 3
    assert sum(catalog.daily(strong.rows, START, END).value) == len(strong.rows)


def test_earthquake_empty_window_has_an_honest_report():
    empty = earthquake_data.within(
        earthquake_data.load(), END, END + pd.Timedelta(days=1)
    ).rows
    assert empty.empty
    assert "No earthquakes" in catalog.bulletin(empty).text
    assert len(catalog.story(empty)) == 1
    assert catalog.daily(empty, END, END + pd.Timedelta(days=1)).value.sum() == 0


def test_volcano_radius_and_publication_time_keep_the_original_science():
    week = volcano_data.load()
    assert {site["id"] for site in week.sites} == {
        "kilauea",
        "mauna-loa",
        "great-sitkin",
        "mount-st-helens",
        "mount-rainier",
        "lassen",
        "long-valley",
    }
    wide = volcano_data.within(week, "kilauea", 50, START, END)
    narrow = volcano_data.within(week, "kilauea", 5, START, END)
    assert set(narrow.readings.id) <= set(wide.readings.id)
    assert (narrow.readings.distance_km <= 5).all()
    assert not wide.readings.id.duplicated().any()
    first = wide.reports.sort_values("time").iloc[0]
    excluded = volcano_data.within(week, "kilauea", 25, START, first.time)
    included = volcano_data.within(
        week, "kilauea", 25, first.time, first.time + pd.Timedelta(seconds=1)
    )
    assert excluded.reports.empty
    assert included.reports.notice_id.tolist() == [first.notice_id]
    assert included.reports.iloc[0]["Published (UTC)"] == first.time.strftime(
        "%d %b %Y · %H:%M"
    )
    assert "not an eruption count" in regional.overview(included).text
    assert 'target="_blank"' in regional.bulletin(included.reports).text


def test_volcano_regions_with_no_data_and_missing_alert_levels_remain_valid():
    week = volcano_data.load()
    for site in week.sites:
        local = volcano_data.within(
            week, site["id"], 5, END, END + pd.Timedelta(days=1)
        )
        assert local.readings.empty and local.reports.empty
        assert local.coverage is None
        assert "does not establish" in regional.bulletin(local.reports).text
    assert "Not reported" in set(week.reports.alert)
    assert "Not reported" in regional.bulletin(week.reports).text
    with pytest.raises(ValueError, match="Unknown volcano"):
        volcano_data.within(week, "missing", 5, START, END)
    with pytest.raises(ValueError, match="radius"):
        volcano_data.within(week, "kilauea", 51, START, END)


@pytest.mark.parametrize(
    "subject,views",
    [
        ("earthquake", ("observations", "briefing", "bulletin", "story")),
        ("volcanology", ("observations", "briefing", "bulletin")),
    ],
)
def test_restored_studies_run_without_storage_and_expose_every_original_view(
    subject, views
):
    folder = ROOT / "notebooks/phenomenologies" / subject
    app = runpy.run_path(str(folder / "notebook.py"))["app"]
    _, definitions = app.run()
    for view in views:
        assert definitions[f"{view}_view"].title
        assert (
            f'value="{view}_view"'
            in (folder / "views" / view / "index.html").read_text()
        )
    if subject == "earthquake":
        assert definitions["events"].id.is_unique
    else:
        assert definitions["readings"].id.is_unique
        assert definitions["reports"].notice_id.is_unique


@pytest.mark.parametrize(
    "subject,view,map_output",
    [
        ("earthquake", "briefing", "earth"),
        ("earthquake", "bulletin", "earth"),
        ("earthquake", "story", "earth"),
        ("volcanology", "briefing", "volcano_map"),
        ("volcanology", "bulletin", "volcano_map"),
    ],
)
def test_report_dependency_graph_does_not_build_the_map(subject, view, map_output):
    notebook = ROOT / "notebooks/phenomenologies" / subject / "notebook.py"
    graph = InternalApp(runpy.run_path(str(notebook))["app"]).graph
    target = next(
        cid for cid, cell in graph.cells.items() if f"{view}_view" in cell.defs
    )
    required = transitive_closure(graph, {target}, children=False)
    outputs = {name for cid in required for name in graph.cells[cid].defs}
    assert map_output not in outputs
    assert "observations_view" not in outputs
    assert not {"facts", "event_table", "reading_details", "reading_table"} & outputs
    if view in {"bulletin", "story"}:
        assert (
            not {
                "magnitude",
                "depth",
                "rate",
                "frequency",
                "thermal_plot",
                "seismic_plot",
            }
            & outputs
        )


@pytest.mark.parametrize("magnitude", ["all", "5+"])
def test_magnitude_choice_restores_the_filter_and_is_shared_by_every_view(
    monkeypatch, magnitude
):
    monkeypatch.setattr(
        layout,
        "link_value",
        lambda name: (magnitude if name == "magnitude" else None, None),
    )
    app = runpy.run_path(
        str(ROOT / "notebooks/phenomenologies/earthquake/notebook.py")
    )["app"]
    _, definitions = app.run()
    assert definitions["strong"].value is (magnitude == "5+")
    expected = earthquake_data.within(
        definitions["week"],
        definitions["start"],
        definitions["end"],
        strong=magnitude == "5+",
    )
    assert definitions["events"].id.tolist() == expected.rows.id.tolist()
    for view in ("observations", "briefing", "bulletin", "story"):
        assert definitions[f"{view}_view"].layout.share == {
            "magnitude": [magnitude, None]
        }


@pytest.mark.parametrize(
    "requested,expected",
    [
        (
            {"volcano": "mauna-loa", "radius": "50"},
            {"volcano": "mauna-loa", "radius": "50"},
        ),
        (
            {"volcano": "missing", "radius": "500"},
            {"volcano": "kilauea", "radius": "25"},
        ),
    ],
)
def test_volcano_choices_restore_validated_inputs_and_are_shared_by_every_view(
    monkeypatch, requested, expected
):
    monkeypatch.setattr(layout, "link_value", lambda name: (requested.get(name), None))
    app = runpy.run_path(
        str(ROOT / "notebooks/phenomenologies/volcanology/notebook.py")
    )["app"]
    _, definitions = app.run()
    assert definitions["volcano"].value == expected["volcano"]
    assert definitions["radius"].value == int(expected["radius"])
    local = definitions["local"]
    restored = volcano_data.within(
        definitions["week"],
        expected["volcano"],
        int(expected["radius"]),
        local.start,
        local.end,
    )
    assert definitions["readings"].id.tolist() == restored.readings.id.tolist()
    assert (
        definitions["reports"].notice_id.tolist() == restored.reports.notice_id.tolist()
    )
    for view in ("observations", "briefing", "bulletin"):
        assert definitions[f"{view}_view"].layout.share == {
            name: [value, None] for name, value in expected.items()
        }
