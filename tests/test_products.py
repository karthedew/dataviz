"""Exercise the publication boundary, dashboard projections and analysis handoff."""

import json
import runpy
import shlex
import shutil

import icechunk as ic
import numpy as np
import pytest
import xarray as xr

from constellation_insights.config.catalog import PAGES, ROOT
from constellation_insights.publishing import jobs
from constellation_insights.publishing.products import _validate_series, load_algorithms
from constellation_insights.storage.store import SAMPLES, Atlas, ingest, repository
from constellation_insights.ui import plots


@pytest.fixture(scope="module")
def atlas():
    repo = ic.Repository.create(ic.in_memory_storage())
    return Atlas(repo, snapshot=ingest(repo))


def test_science_pages_discover_products_from_their_snapshot(atlas):
    assert not atlas.products("overview")
    assert "products" not in plots.overview(atlas).model
    for page in PAGES:
        figure = (
            plots.volcanology(atlas)
            if page == "volcanology"
            else plots.dashboard(atlas, page, atlas.study(page))
        )
        products = figure.model["products"]
        assert products
        assert {p["key"] for p in products} == {p["key"] for p in atlas.products(page)}
        assert all(page in p["pages"] and p["input_hashes"] for p in products)
        html = figure.document(assets_url="/assets", analysis_url="/analysis/")
        assert "products.js" in html and "products.css" in html
        assert '"analysisUrl":"/analysis/"' in html


def test_custom_series_cannot_hide_gaps_or_misstate_the_replay_interval(atlas):
    series = atlas.derived("lightning_energy")
    _validate_series(series, 3)
    with pytest.raises(ValueError, match="regularly spaced"):
        _validate_series(series.isel(time=[0, 1, 3]), None)
    with pytest.raises(ValueError, match="matching the series interval"):
        _validate_series(series, 6)


@pytest.mark.parametrize("name", ["lightning_energy", "storm_detection"])
def test_analysis_preserves_version_membership_and_export_times(atlas, name):
    ds = atlas.derived(name)
    key = ds.attrs["product"]["key"]
    params = {"snapshot": atlas.snapshot, "product": key, "study": "products"}
    if name == "storm_detection":
        cluster = ds.attrs["storms"][-1]["id"]
        params.update(study="storms", storm=cluster)
        expected = ds.isel(obs=ds.storm == cluster)
    else:
        expected = ds.isel(time=ds["count"] > 0)
    app = runpy.run_path(str(ROOT / "notebooks/analysis.py"))["app"]
    _, defs = app.run(defs={"atlas": atlas, "params": params})
    records = defs["records"]
    assert len(records) > 0
    np.testing.assert_array_equal(records["time_utc"], expected.time.values)
    np.testing.assert_array_equal(records["value"], expected.value.values)
    if name == "storm_detection":
        np.testing.assert_array_equal(records["source_obs"], expected.source_obs)
    else:
        np.testing.assert_array_equal(records["input_count"], expected["count"])
    for frame in (records, defs["intervals"]):
        assert frame["product"].eq(key).all()
        assert frame["snapshot"].eq(atlas.snapshot).all()
    command = shlex.split(defs["edit_command"])
    for flag, value in params.items():
        assert f"--{flag}={value}" in command


def package(root, version, hours=3):
    folder = root / version
    folder.mkdir(parents=True, exist_ok=True)
    manifest = folder / "algorithm.toml"
    manifest.write_text(f"""
id = "energy"
version = "{version}"
name = "Peak energy"
description = "Highest sampled energy per interval"
pages = ["weather", "lightning"]
kind = "series"
[inputs]
observations = "observations/lightning"
clock = "orbits"
[parameters]
hours = {hours}
closed = "left"
statistic = "max"
""")
    (folder / "compute.py").write_text(
        "from constellation_insights.publishing.aggregations import compute\n"
    )
    return manifest


def test_versions_retry_dry_run_and_failed_code_are_isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORE", str(tmp_path / "store"))
    repo = repository()
    root = tmp_path / "algorithms"
    package(root, "1.2.0")
    first = Atlas(repo, snapshot=ingest(repo, algorithms=root))
    package(root, "1.10.0", hours=6)
    assert jobs.derive(algorithms=root, dry_run=True)["changed"]
    assert repo.lookup_branch("main") == first.snapshot
    with pytest.raises(KeyError):
        first.derived("energy@1.10.0")
    result = jobs.derive(algorithms=root)
    latest = Atlas(repo, snapshot=result["snapshot"])
    assert latest.products("weather") == latest.products("lightning")
    assert len(latest.products()) == 2
    assert latest.derived("energy").sizes["time"] == 28
    xr.testing.assert_identical(
        first.derived("energy"), latest.derived("energy", version="1.2.0")
    )
    assert jobs.derive(algorithms=root) == {**result, "changed": False}

    package(root, "1.10.0", hours=12)
    changed = jobs.derive(algorithms=root)
    assert changed["changed"]
    assert Atlas(repo, changed["snapshot"]).derived("energy").sizes["time"] == 14
    # The first recipe is staged before this second one fails. Neither may advance.
    package(root, "1.10.0", hours=24)
    (root / "1.2.0" / "compute.py").write_text(
        "def compute(inputs, parameters): raise ValueError('offline')\n"
    )
    with pytest.raises(ValueError, match="offline"):
        jobs.derive(algorithms=root)
    assert repo.lookup_branch("main") == changed["snapshot"]
    assert latest.derived("energy").sizes["time"] == 28


def test_source_change_updates_products_and_preserves_gaps(tmp_path):
    repo = ic.Repository.create(ic.in_memory_storage())
    root = tmp_path / "algorithms"
    package(root, "1.0.0")
    before = Atlas(repo, snapshot=ingest(repo, algorithms=root))
    source = shutil.copytree(SAMPLES, tmp_path / "samples")
    file = source / "samples" / "lightning.json"
    doc = json.loads(file.read_bytes())
    doc["records"] = [{**doc["records"][0], "value": 57}]
    file.write_text(json.dumps(doc))
    current = Atlas(repo, snapshot=ingest(repo, source, algorithms=root))
    assert before.products()[0]["input_hashes"] != current.products()[0]["input_hashes"]
    assert current.snapshot == ingest(repo, source, algorithms=root)
    series = current.derived("energy")
    assert series["count"].sum() == 1
    figure = plots.dashboard(current, "weather", current.study("weather"))
    rows = figure.model["products"][0]["rows"]
    assert [r["value"] for r in rows if r["count"]] == [57]
    assert all(r["value"] is None for r in rows if not r["count"])
    layer = plots.product_layer(current, "energy")
    assert layer.data.sizes["obs"] == 1
    valid = series.time.values[series["count"].values > 0]
    np.testing.assert_array_equal(
        layer.data.time.values, valid + np.timedelta64(3, "h")
    )


def test_rejects_duplicate_versions_and_overview_assignments(tmp_path):
    manifest = package(tmp_path, "1.0.0")
    duplicate = package(tmp_path, "2.0.0")
    duplicate.write_text(manifest.read_text())
    with pytest.raises(ValueError, match="duplicate product"):
        load_algorithms(tmp_path)
    duplicate.write_text(manifest.read_text().replace("weather", "overview"))
    with pytest.raises(ValueError, match="pages"):
        load_algorithms(tmp_path)
