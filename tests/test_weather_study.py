"""The composed Weather views retain source identity and meaningful comparisons."""

import json
import re
import runpy
from datetime import UTC, datetime
from html import unescape
from pathlib import Path
from types import SimpleNamespace

import marimo as mo
import pandas as pd
import pytest

import constellation_insights as ci
from notebooks.phenomenologies.weather import reports

ROOT = Path(__file__).resolve().parents[1]
NOTEBOOK = ROOT / "notebooks/phenomenologies/weather/notebook.py"


def component(html, tag):
    data = re.search(rf"<{tag}[^>]*? data-view='([^']*)'", html)[1]
    return json.loads(unescape(data))


@pytest.fixture
def run(monkeypatch):
    def session(
        window="24h", selected=None, freezing=None, shared=None, overrides=None
    ):
        query = {"ci_window": window, "_ci_host": "weather-host"}
        if selected is not None:
            query["sel.report"] = selected
        if shared is not None:
            query["sel.temperature_filter"] = shared
        params = SimpleNamespace(to_dict=lambda: query, get=query.get)
        monkeypatch.setattr(mo, "running_in_notebook", lambda: True)
        monkeypatch.setattr(mo, "query_params", lambda: params)
        monkeypatch.setattr(
            mo, "app_meta", lambda: SimpleNamespace(request=SimpleNamespace(meta={}))
        )
        monkeypatch.setattr(ci, "state", lambda *_: {"window": window})
        definitions = (
            {} if freezing is None else {"freezing": mo.ui.switch(value=freezing)}
        )
        definitions.update(overrides or {})
        return runpy.run_path(str(NOTEBOOK))["app"].run(defs=definitions)[1]

    return session


@pytest.mark.parametrize("choice", ["all", "freezing", "unrecognized"])
def test_shared_temperature_filter_restores_same_counts_in_every_view(run, choice):
    defs = run(shared=choice)
    filtered = choice == "freezing"
    assert defs["freezing"].value is filtered
    expected = (
        defs["measured"].loc[defs["measured"].value < 0]
        if filtered
        else defs["measured"]
    )
    assert defs["observations"].report_id.tolist() == expected.report_id.tolist()
    assert f"<dd>{len(expected):,}</dd>" in defs["metrics"].text
    for view in ("observations_view", "briefing", "bulletin"):
        rendered = mo.as_html(defs[view]).text
        assert component(rendered, "ci-share")["values"]["temperature_filter"] == [
            "freezing" if filtered else "all",
            None,
        ]
        assert defs["metrics"].text in rendered
        assert "Only reports below freezing" in rendered


def test_latest_airports_and_details_identify_actual_selected_reports(run):
    defs = run()
    rows = defs["measured"].set_index("report_id")
    assert len(rows) == 1068
    assert rows.index.is_unique
    table = component(defs["airport_table"].text, "ci-table")
    details = component(defs["report_details"].text, "ci-details")
    assert len(table["ids"]) == 137
    assert set(table["ids"]) < set(details["rows"]) == set(rows.index)
    for key in table["ids"]:
        row = rows.loc[key]
        assert row.time == rows.loc[rows.label == row.label, "time"].max()
        fields = dict(zip(details["fields"], details["rows"][key], strict=True))
        assert fields["Temperature (°C)"] == row.value
        assert fields["title"] == f"Airport {row.label}"
    assert component(defs["weather_map"].text, "ci-frame") == {
        "layer": "temperatures",
        "focus": True,
    }


def test_selected_report_history_is_only_that_airport_and_selection_is_stable(run):
    short = run("6h")
    assert short["observations_view"].layout.grid.rows[0].outputs == (
        short["temperature_trend"],
    )
    selected = short["airports"].iloc[0]
    for window in ("6h", "24h"):
        defs = run(window, selected=selected.report_id)
        assert defs["chosen_report"].value == selected.report_id
        assert defs["observations_view"].layout.grid.rows[0].outputs == (
            defs["station_history"],
            defs["temperature_trend"],
        )
        chart = component(defs["station_history"].text, "ci-series")
        history = defs["measured"].loc[defs["measured"].label == selected.label]
        assert chart["label"] == f"{selected.label} · Air temperature"
        assert chart["points"] == [
            [int(row.time.timestamp() * 1000), row.value]
            for row in history.itertuples()
        ]


def test_freezing_filter_preserves_source_and_original_report_keys(run):
    normal, filtered = run(), run(freezing=True)
    assert filtered["observations"].value.lt(0).all()
    assert set(filtered["report"].ids) == set(normal["report"].ids)
    assert (
        filtered["observations"].report_id.tolist()
        == normal["measured"].loc[normal["measured"].value < 0, "report_id"].tolist()
    )
    assert len(filtered["airports"]) < len(normal["airports"])
    warm = normal["measured"].loc[normal["measured"].value >= 0].iloc[0]
    hidden = run(selected=warm.report_id, freezing=True)
    assert hidden["chosen_report"].value == warm.report_id
    assert "Outside the current filter" in hidden["selection_notice"].text
    assert (
        warm.report_id not in component(hidden["airport_table"].text, "ci-table")["ids"]
    )


def test_comparisons_use_station_relative_temperature_and_solar_hours():
    rows = pd.DataFrame(
        {
            "label": ["A", "A", "B", "B"],
            "lat": [40, 40, 40, 40],
            "lon": [90, 90, 90, 90],
            "value": [10, 20, -10, 0],
            "time": pd.to_datetime(
                [
                    "2026-12-15T00:00Z",
                    "2026-12-15T08:00Z",
                    "2026-12-15T00:00Z",
                    "2026-12-15T08:00Z",
                ]
            ),
        }
    )
    group = reports.comparisons(rows)[1]
    assert group["label"] == "30–60° N"
    assert group["count"] == 4
    assert group["cycle"] == [None, -5, None, 5, None, None]
    assert group["quantiles"][1] == 5


def test_empty_calendar_still_renders_all_views_without_invented_weather(run):
    start = datetime(2027, 1, 1, tzinfo=UTC)
    end = datetime(2027, 1, 2, tzinfo=UTC)
    source, rows = reports.load(ROOT, start, end)
    assert rows.empty
    defs = run(
        overrides={
            "source": source,
            "measured": reports.describe(rows),
            "start": start,
            "end": end,
        }
    )
    assert defs["story"] == []
    assert defs["finding"] is None
    assert component(defs["airport_table"].text, "ci-table")["rows"] == []
    for name in ("observations_view", "briefing", "bulletin"):
        assert "Weather" in mo.as_html(defs[name]).text


def test_load_uses_exclusive_end_and_never_mutates_cached_sample():
    start = datetime(2026, 12, 15, 12, tzinfo=UTC)
    end = datetime(2026, 12, 15, 18, tzinfo=UTC)
    source, rows = reports.load(ROOT, start, end)
    assert len(rows)
    assert rows.time.ge(start).all() and rows.time.lt(end).all()
    rows.loc[:, "value"] = 999
    source["agency"] = "changed"
    actual_source, actual_rows = reports.load(ROOT, start, end)
    assert actual_source["agency"] == "Iowa State IEM"
    assert actual_rows.value.ne(999).all()
