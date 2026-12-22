"""Keep observational coordinates, dated region reports and forecasts distinguishable."""

import json
import runpy
import shutil

import icechunk as ic
import numpy as np
import pytest
import xarray as xr

from constellation_insights.config.catalog import routes
from constellation_insights.science import solar
from constellation_insights.storage.store import SAMPLES, Atlas, ingest
from constellation_insights.ui import plots


def catalog():
    return json.loads((SAMPLES / "solar_events.json").read_bytes())


def test_solar_publication_and_notebook_are_lossless_and_optional(tmp_path):
    repo = ic.Repository.create(ic.in_memory_storage())
    source = shutil.copytree(SAMPLES, tmp_path / "data")
    original = Atlas(repo, snapshot=ingest(repo, source))
    assert original.snapshot == ingest(repo, source)
    app = runpy.run_path(str(routes()["space_weather"]))["app"]
    _, defs = app.run(defs={"atlas": original})
    model = defs["dashboard"].model
    assert model["solarEvents"] == catalog()
    assert len(model["kp"]["outlook"]) == 27
    assert model["kp"]["outlook"][-1] == {"date": "2027-01-09", "kp": 2}
    assert len(model["solarWind"]["speed"]) == len(model["solarWind"]["bz"]) == 7 * 144
    assert defs["forecast"].m.attrs["units"] == "%"
    assert (
        defs["sunspot_regions"].area.attrs["units"]
        == "millionths of a solar hemisphere"
    )
    assert defs["flares"].lon.attrs["positive"] == "west"
    assert defs["flares"].peak.dtype.kind == "M"
    assert len(defs["flares"].peak) == len(catalog()["events"])
    page = plots.solar_disk(original)
    assert page.model["defaultView"] == "observations"
    markup = page.document(assets_url="/assets")
    for script in (
        "solar-disk",
        "solar-replay",
        "solar-motion",
        "solar-surface",
        "solar-plots",
    ):
        assert f"/assets/{script}.js?v=" in markup
    player = plots.solar_disk(
        original, autoplay=True, hours_per_second=0.5, tail_hours=3
    )
    assert player.model["solarPlayback"] == {
        "autoplay": True,
        "hoursPerSecond": 0.5,
        "tailHours": 3,
    }
    with pytest.raises(ValueError, match="solar playback"):
        plots.solar_disk(original, tail_hours=0)
    assert "solarEvents" not in plots.overview(original).model
    file = source / "solar_events.json"
    doc = catalog()
    doc["forecast"]["days"][0]["x"] = 120
    file.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="forecast"):
        ingest(repo, source)
    assert repo.lookup_branch("main") == original.snapshot

    file.unlink()
    legacy = Atlas(repo, snapshot=ingest(repo, source))
    assert legacy.solar() is None
    with pytest.raises(ValueError, match="solar event catalog"):
        plots.solar_disk(legacy)
    _, defs = app.run(defs={"atlas": legacy})
    assert "solarEvents" not in defs["dashboard"].model
    assert plots.solar_disk(original).model["solarEvents"] == catalog()


def test_wind_means_align_on_utc_boundaries_without_filling_missing_samples():
    def feed(minutes, values):
        times = np.datetime64("2026-12-09T00:00") + np.array(minutes, "timedelta64[m]")
        return xr.Dataset({"value": ("obs", values)}, coords={"time": ("obs", times)})

    data = {
        "solar_wind": feed(
            [-1, 0, 9, 10, 11, 10080], [800, 400, 440, 390, np.nan, 700]
        ),
        "imf_bz": feed([10, 14, 29, 40], [-2, 2, -3, 5]),
    }
    model = solar.wind_model(data, "2026-12-16T00:00Z")
    assert model["step"] == 600_000
    assert model["speed"][:3] == [420, 390, None]
    assert model["bz"][:5] == [None, 0, -3, None, 5]
    assert sum(x is not None for x in model["speed"]) == 2
    json.dumps(model, allow_nan=False)


def test_solar_positions_need_provenance_and_correct_region_time():
    doc = catalog()
    row = next(e for e in doc["events"] if e["position_source"] == "region")
    row["lat"] += 1
    with pytest.raises(ValueError, match="estimate"):
        solar.payloads(doc)
    row["region_time"] = doc["start"]
    with pytest.raises(ValueError, match="region report"):
        solar.payloads(doc)
    row["position_source"] = None
    with pytest.raises(ValueError, match="position source"):
        solar.payloads(doc)


def test_quiet_sun_and_missing_coordinates_preserve_missing_values():
    doc = catalog()
    doc["events"] = [e for e in doc["events"] if not e["position_source"]]
    doc["regions"] = []
    parts = solar.payloads(doc)
    flares = solar.dataset("solar/flares", json.loads(parts["solar/flares"]))
    assert np.isnan(flares.lat).all()
    assert np.isnat(flares.region_time).all()
    doc["events"] = []
    data = {
        group.split("/")[1]: solar.dataset(group, json.loads(payload))
        for group, payload in solar.payloads(doc).items()
    }
    assert solar.disk_model(data) == doc
