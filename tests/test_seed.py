"""The samples of the first collectors enter the lake once, in the declared units."""

import json
import shutil
from datetime import datetime, timedelta

import numpy as np
import pytest

from constellation_insights.cli import legacy as cli
from constellation_insights.collection import seed
from constellation_insights.storage.lake import Lake
from constellation_insights.storage.store import SAMPLES

END = datetime.fromisoformat("2026-12-16T04:00:00Z")


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_LAKE", str(tmp_path / "lake"))


def document(name):
    return json.loads((SAMPLES / name).read_bytes())


def shifted(folder, by):
    """The bundled files as if they had been collected `by` later."""

    def move(records):
        for row in records:
            row["time"] = (datetime.fromisoformat(row["time"]) + by).isoformat()

    for name, _ in seed.TARGETS.values():
        doc = document(name)
        for part in (doc, doc.get("fire", {})):
            move(part.get("records", []))
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(json.dumps(doc))
    return folder


def added(results):
    return {id: result["added"] for id, result in results.items()}


def test_every_bundled_record_is_stored_and_a_second_run_changes_nothing():
    first = seed.seed(SAMPLES)
    for id, result in first.items():
        assert result["added"] == result["read"] == Lake().info(id).rows
        assert result["rejected"] == {}
    lake = Lake()
    for id in first:
        lake.info(id)
    assert set(added(seed.seed(SAMPLES)).values()) == {0}
    again = Lake()
    for id in first:
        again.info(id)
    assert again.pins == lake.pins


def test_values_carry_the_declared_units_and_the_parts_of_the_label():
    seed.seed(SAMPLES)
    lake = Lake()
    xrays = lake.read("noaa_swpc/xrs_15m")
    old = document("samples/space_weather.json")["records"]
    assert xrays["flux"].attrs["units"] == "W m-2"
    np.testing.assert_allclose(xrays["flux"], [r["value"] * 1e-6 for r in old])
    assert set(xrays["platform"].values) == {"GOES-18"}

    flash = lake.read("noaa_glm/weekly_sample").isel(obs=0)
    row = document("samples/lightning.json")["records"][0]
    assert f"GOES-19 GLM · {flash['flash'].item()}" == row["label"]
    assert flash["energy"].item() == row["value"]

    fires = lake.read("nasa_firms/detections_thinned")
    assert set(fires["confidence"].values) == {"nominal", "high"}
    airports = lake.read("iem_metar/reports_3h")
    assert "FYWH" in airports["station"].values
    storms = lake.read("noaa_glm/storm_cases")["storm"].values
    assert set(storms) == {s["id"] for s in document("storms.json")["storms"]}


def test_a_later_week_only_fills_the_time_after_the_first(tmp_path):
    before = added(seed.seed(SAMPLES))
    # Samples that overlap by six days and were taken an hour off the first ones.
    by = timedelta(hours=25)
    after = added(seed.seed(shifted(tmp_path / "week", by)))
    week = 7 * 24
    for id in ("noaa_glm/weekly_sample", "noaa_swpc/xrs_15m", "iem_metar/reports_3h"):
        assert 0.6 * 25 / week < after[id] / before[id] < 1.4 * 25 / week
    xrays = Lake().read("noaa_swpc/xrs_15m")["time"].values
    assert np.diff(xrays).max() < np.timedelta64(45, "m")


def test_a_week_after_a_long_pause_is_stored_whole(tmp_path):
    before = added(seed.seed(SAMPLES))
    assert added(seed.seed(shifted(tmp_path, timedelta(days=30)))) == before


def test_a_folder_without_a_file_fills_the_rest(tmp_path, monkeypatch, capsys):
    shutil.copytree(SAMPLES / "samples", tmp_path / "week/samples")
    command = [
        "constellation-insights",
        "pipeline",
        "seed",
        "--from-dir",
        str(tmp_path / "week"),
    ]
    monkeypatch.setattr("sys.argv", command)
    with pytest.raises(SystemExit) as stop:
        cli.main()
    assert stop.value.code == 1
    results = json.loads(capsys.readouterr().out)
    assert "noaa_glm/storm_cases" not in results
    assert results["nasa_firms/summit_pixels"] == {"missing": "volcano_events.json"}
    assert results["iem_metar/reports_3h"]["added"] == 7696


def test_one_failing_collector_does_not_cost_the_others(tmp_path, monkeypatch):
    ran = []

    def run(command, **_):
        script, *args = command[3:]
        ran.append((script.name, args))
        if "space_weather" in args:
            raise seed.subprocess.CalledProcessError(1, command)
        if "fire" in args:
            args[args.index("--save-firms") + 1].write_text("csv")
        if script.name == "volcanoes.py":
            args[args.index("--output") + 1].write_text("{}")

    monkeypatch.setattr(seed.subprocess, "run", run)
    seed.collect(tmp_path, END)
    names = [name for name, _ in ran]
    assert names == ["refresh.py"] * 4 + ["volcanoes.py", "volcano_events.py"]
    assert all(END.isoformat() in args for _, args in ran[:5])
    assert not (tmp_path / "storms.json").exists()
