"""State of Health notebooks read files of the project and never claim a reading."""

import json
import runpy
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import marimo as mo
import pandas as pd
import pytest

from constellation_insights.config.application import load_app
from constellation_insights.notebook_state.session import KEY, describe
from notebooks.shared import health
from notebooks.shared.window import interval
from notebooks.soh import data as soh_data

ROOT = Path(__file__).resolve().parents[1]
CATALOG = load_app(ROOT / "constellation-insights.toml").satellites
START = datetime(2026, 12, 11, 10, 1, tzinfo=UTC)
END = datetime(2026, 12, 11, 16, 2, tzinfo=UTC)
MISSING = "No reading in this time range"


def run(monkeypatch, satellite_id, root=ROOT):
    """The grid of a notebook in a session that the application opened."""
    session = {"satellite": describe(CATALOG[satellite_id]), "satellites": True}
    meta = SimpleNamespace(request=SimpleNamespace(meta={KEY: session}))
    query = {"ci_from": "2026-12-11T10:01Z", "ci_to": "2026-12-11T16:02Z"}
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_DEV_CONFIG", raising=False)
    monkeypatch.setattr(mo, "app_meta", lambda: meta)
    monkeypatch.setattr(mo, "running_in_notebook", lambda: True)
    params = SimpleNamespace(to_dict=lambda: query, get=query.get)
    monkeypatch.setattr(mo, "query_params", lambda: params)
    monkeypatch.setattr(soh_data, "ROOT", root)
    path = CATALOG.notebook(satellite_id)
    _, defs = runpy.run_path(str(path))["app"].run()
    return defs["health_view"]._repr_html_()


@pytest.mark.parametrize("id", [i for i in CATALOG if CATALOG.notebook(i)])
def test_every_notebook_is_a_grid_without_the_name_of_its_satellite(monkeypatch, id):
    html = run(monkeypatch, id)
    source = CATALOG.notebook(id).read_text()
    for own in (id, CATALOG[id].name):
        assert own not in html and own not in source
    assert MISSING in html
    assert ("modelled (SGP4)" in html) == (id != "37849")


def test_the_two_goes_grids_differ(monkeypatch):
    rows = [run(monkeypatch, id).count("ci-row") for id in ("60133", "51850")]
    assert rows[0] != rows[1]


def test_track_is_the_bundled_model_within_a_half_open_range():
    rows = soh_data.track(ROOT, "60133", START, END)
    assert list(rows) == soh_data.TRACK
    assert START <= rows.time.min() and rows.time.max() < END
    assert len(rows) == 120  # every three minutes from 10:03 to 16:00
    document = json.loads((ROOT / "data/orbits.json").read_bytes())
    positions = next(s for s in document["satellites"] if s["id"] == "60133")
    first = int((rows.time[0] - pd.Timestamp(document["start"])).total_seconds() / 180)
    assert rows.iloc[0, 1:].tolist() == positions["positions"][first]


def test_nothing_is_made_up_for_missing_files(tmp_path):
    for rows, columns in (
        (soh_data.track(ROOT, "37849", START, END), soh_data.TRACK),
        (soh_data.track(tmp_path, "60133", START, END), soh_data.TRACK),
        (soh_data.readings(tmp_path, "60133", START, END), soh_data.READINGS),
    ):
        assert rows.empty and list(rows) == columns


def unescape(component):
    """Markup with the letters that its JSON escapes."""
    return component._repr_html_().encode().decode("unicode_escape")


@pytest.fixture
def recorded(tmp_path):
    def reading(time, metric, body="60133", **fields):
        return {"body": body, "time": time, "metric": metric, "unit": "", **fields}

    temperature = {"instrument": "EXIS", "unit": "°C"}
    metric = "XRS circuit board 1 temperature"
    mode = {"instrument": "EXIS", "metric": "XRS operating mode"}
    records = [
        reading("2026-12-11T12:00:00Z", metric, value=21.5, **temperature),
        reading("2026-12-11T10:01:00Z", metric, value=20.5, **temperature),
        reading("2026-12-11T16:02:00Z", metric, value=99, **temperature),
        reading("2026-12-11T12:00:00Z", metric, body="51850", value=5, **temperature),
        reading("2026-12-11T11:00:00Z", text="Normal", **mode),
        reading("2026-12-11T12:00:00Z", text="Normal", **mode),
        reading("2026-12-11T13:00:00Z", text="Safe", **mode),
    ]
    (tmp_path / "data").mkdir()
    (tmp_path / "data/operations.json").write_text(json.dumps({"records": records}))
    config = (ROOT / "constellation-insights.toml").read_text()
    (tmp_path / "constellation-insights.toml").write_text(config)
    return tmp_path


def test_readings_belong_to_one_satellite_and_range(recorded):
    rows = soh_data.readings(recorded, "60133", START, END)
    assert list(rows) == soh_data.READINGS
    assert rows.value.dropna().tolist() == [20.5, 21.5]
    assert rows.time.is_monotonic_increasing


def test_recorded_readings_replace_the_notice(monkeypatch, recorded):
    rows = soh_data.readings(recorded, "60133", START, END)
    metric = "XRS circuit board 1 temperature"
    chart = health.chart(rows, metric, instrument="EXIS")
    assert "21.5" in chart._repr_html_() and "°C" in unescape(chart)
    # The same name on another instrument is another measurement.
    assert MISSING in health.chart(rows, metric, instrument="ABI")._repr_html_()
    states = health.words(rows, "XRS operating mode", instrument="EXIS")
    assert MISSING not in states.text
    # A state that did not change is listed once.
    assert states.text.count("Normal") == 1 and "2026-12-11 13:00" in states.text
    newest = health.latest(rows).text
    assert "21.5" in newest and "20.5" not in newest and "Safe" in newest
    assert run(monkeypatch, "60133", recorded).count(MISSING) == 2


def test_the_interval_is_the_one_of_the_calendar():
    chosen = {"from": "2026-12-11T10:01Z", "to": "2026-12-11T16:02Z"}
    assert interval(chosen) == (START, END)
    start, end = interval({"window": "6h"})
    assert (end - start).total_seconds() == 6 * 3600


def test_health_cannot_open_the_lakehouse():
    code = (
        "import sys; import notebooks.soh.data; "
        "print([m for m in sys.modules if m.startswith('constellation_insights.')"
        " and m.split('.')[1] in ('live', 'store', 'lake')])"
    )
    ran = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert ran.stdout.strip() == "[]", ran.stderr
