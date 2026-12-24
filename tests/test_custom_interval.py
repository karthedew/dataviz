"""The same UTC selection reaches both Marimo notebooks and their sample readers."""

import runpy
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import marimo as mo
import pytest

import constellation_insights as ci
from constellation_data.fixtures import sample
from constellation_insights.config.application import load_app

ROOT = Path(__file__).resolve().parents[1]
# Fire has a detection exactly on each boundary. Only the first belongs here.
START = "2026-12-09T04:10:00Z"
END = "2026-12-09T07:07:00Z"


def run(monkeypatch, key):
    """A notebook in a session that the application opened with START and END."""
    query = {"ci_from": START, "ci_to": END}
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_DEV_CONFIG", raising=False)
    monkeypatch.setattr(mo, "running_in_notebook", lambda: True)
    params = SimpleNamespace(to_dict=lambda: query, get=query.get)
    monkeypatch.setattr(mo, "query_params", lambda: params)
    notebook = ROOT / "notebooks/phenomenologies" / key / "notebook.py"
    _, defs = runpy.run_path(str(notebook))["app"].run()
    assert defs["controls"] is None
    return defs


def test_same_interval_in_both_notebooks(monkeypatch):
    defs = run(monkeypatch, "fire")
    data = defs["page"].read("detections")
    assert data.start == datetime.fromisoformat(START)
    assert data.end == datetime.fromisoformat(END)
    assert data.start <= data.rows.time.min() <= data.rows.time.max() < data.end
    assert data.rows.time.min() == data.start
    view = defs["view"]
    assert view.metrics.count.text == "98"
    assert sum(view.panels.distribution.counts) == 98
    # Lightning studies one continuous hour on 15 Dec, which this range leaves out.
    defs = run(monkeypatch, "lightning")
    assert (defs["start"], defs["end"]) == (data.start, data.end)
    assert not defs["result"].covered and not defs["source"].flashes.sizes["obs"]
    assert "No coverage in this time range" in defs["observations_view"]._repr_html_()


def test_empty_custom_interval_does_not_fall_back_to_preset():
    state = {"from": START, "to": "2026-12-09T04:11Z"}
    view = ci.page("lightning", read=sample, state=state).show()
    assert view.metrics.count.text == "0"
    assert view.metrics.median.text == "Unavailable"
    assert "No measurements" in view._repr_html_()


@pytest.mark.parametrize("window", ["6h", "24h", "3d", "7d"])
def test_shared_preset_explicit_window_and_calendar_agree(window):
    app = load_app(ROOT / "constellation-insights.toml")
    calendar = next(c.calendar for c in app.choices if c.key == "window")
    state = {"window": window, "sensor": "A"}
    start, end = calendar.interval(state)
    bounds = {"from": start.isoformat(), "to": end.isoformat()}
    project = ci.project(ROOT, read=sample)
    shared = project.page("fire", state=state)
    explicit = project.page("fire", window=window)
    custom = project.page("fire", state=bounds)
    assert shared.show()._repr_html_() == explicit.show()._repr_html_()
    assert shared.show()._repr_html_() == custom.show()._repr_html_()


def test_choose_single_time_source():
    with pytest.raises(ValueError, match="either window or state"):
        ci.page("fire", window="6h", state={"from": START, "to": END})


@pytest.mark.parametrize(
    "state",
    [
        {"from": START},
        {"to": END},
        {"from": START, "to": END, "window": "6h"},
        {"from": START, "to": START},
        {"from": END, "to": START},
        {"from": "2026-12-09T04:10", "to": END},
        {"window": "invalid"},
    ],
)
def test_invalid_state_rejected_before_read(state):
    with pytest.raises(ValueError):
        ci.page("fire", state=state)
