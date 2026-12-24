"""A fire point and its detail panel identify the same source observation."""

import json
import re
import runpy
from html import unescape
from pathlib import Path
from types import SimpleNamespace

import marimo as mo
import pytest

import constellation_insights as ci
from constellation_data.fixtures import sample

ROOT = Path(__file__).resolve().parents[1]
NOTEBOOK = ROOT / "notebooks/phenomenologies/fire/notebook.py"


@pytest.fixture
def run(monkeypatch):
    def session(window="24h", selected=None):
        query = {"ci_window": window, "_ci_host": "fire-host"}
        if selected is not None:
            query["sel.anomaly"] = selected
        params = SimpleNamespace(to_dict=lambda: query, get=query.get)
        monkeypatch.setattr(mo, "running_in_notebook", lambda: True)
        monkeypatch.setattr(mo, "query_params", lambda: params)
        monkeypatch.setattr(
            mo, "app_meta", lambda: SimpleNamespace(request=SimpleNamespace(meta={}))
        )
        page = ci.page("fire", read=sample, window=window)
        return runpy.run_path(str(NOTEBOOK))["app"].run(defs={"page": page})[1]

    return session


def component(html, tag):
    data = re.search(rf"<{tag}[^>]*? data-view='([^']*)'", html)[1]
    return json.loads(unescape(data))


def test_every_map_point_has_the_same_stable_identity_and_measurement_as_its_details(
    run,
):
    defs = run()
    rows = defs["anomalies"].set_index("anomaly_id")
    layer = defs["detection_layer"]
    detail = component(defs["anomaly_details"].text, "ci-details")
    assert rows.index.is_unique
    assert len(rows) == len(defs["detections"].rows) == len(layer)
    assert set(layer.columns["key"]) == set(detail["rows"]) == set(rows.index)
    for key, value, time in zip(
        layer.columns["key"], layer.columns["value"], layer.columns["time"], strict=True
    ):
        shown = dict(zip(detail["fields"], detail["rows"][key], strict=True))
        row = rows.loc[key]
        assert shown["FRP (MW)"] == value == row.frp
        assert int(row.time.timestamp() * 1000) == time
        assert shown["Latitude (°)"] == row.lat
        assert shown["Longitude (°)"] == row.lon
        assert shown["Platform"] == row.platform
        assert shown["Instrument"] == "VIIRS"
        assert shown["Confidence"] in {"nominal", "high"}
        assert shown["Source"] == "NASA FIRMS · Offline sample"
    page = defs["observations_view"]._repr_html_()
    assert component(page, "ci-frame") == {"layer": "detections", "focus": True}
    assert defs["chosen_anomaly"] is defs["anomaly"].ui
    assert page.count('class="ci-workspace"') == 1
    assert page.count('data-host="fire-host"') == 1


def test_selected_anomaly_survives_a_window_change_when_the_source_observation_remains(
    run,
):
    day = run()
    short = run("6h")
    chosen = short["anomalies"].iloc[-1]
    assert chosen.anomaly_id in day["anomaly"].ids
    for window in ("24h", "6h"):
        defs = run(window, selected=chosen.anomaly_id)
        assert defs["chosen_anomaly"].value == chosen.anomaly_id
        assert defs["chosen_anomaly"].status == "selected"
        payload = component(defs["anomaly_details"].text, "ci-details")
        selected = dict(
            zip(payload["fields"], payload["rows"][chosen.anomaly_id], strict=True)
        )
        assert selected["FRP (MW)"] == chosen.frp
        assert selected["Location"] == chosen.Location
        assert selected["Observed (UTC)"] == f"{chosen.time.tz_localize(None)} UTC"


def test_anomaly_outside_the_selected_window_is_not_reassigned_to_another_point(run):
    day = run()
    earlier = day["anomalies"].iloc[0].anomaly_id
    short = run("6h", selected=earlier)
    assert earlier not in short["anomaly"].ids
    assert short["chosen_anomaly"].value is None
    assert short["chosen_anomaly"].status == "unavailable"
