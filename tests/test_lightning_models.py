"""Exercise the model switcher against the bundled continuous study hour."""

import runpy
from types import SimpleNamespace

import pytest

from constellation_insights.catalog import ROOT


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
