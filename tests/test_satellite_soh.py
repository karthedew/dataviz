"""Every enabled satellite has its own State of Health notebook, which
test_soh_notebooks.py runs. One generic notebook opens any body in the editor."""

import runpy

import icechunk as ic
import pytest

from constellation_data.health import collection
from constellation_data.storage.store import Atlas
from constellation_insights.config.catalog import PAGES, ROOT
from constellation_insights.config.registry import load_registry

SOH_NOTEBOOK = ROOT / "notebooks/soh/generic/notebook.py"


def run(atlas, body_id, data=None):
    app = runpy.run_path(str(SOH_NOTEBOOK))["app"]
    _, defs = app.run(defs={"atlas": atlas, "body_id": body_id, "soh_data": data})
    return defs["dashboard"]


@pytest.fixture(scope="module")
def atlas():
    return Atlas(ic.Repository.create(ic.in_memory_storage()))


def test_satellite_notebooks_cover_enabled_registry_separately_from_science():
    registry = load_registry()
    notebooks = {id: ROOT / sat["soh_notebook"] for id, sat in registry.items()}
    assert len(set(notebooks.values())) == len(registry)
    assert not set(notebooks) & set(load_registry(enabled=False))
    assert not set(notebooks) & set(PAGES)
    for path in (*notebooks.values(), SOH_NOTEBOOK):
        assert path.parent.parent == ROOT / "notebooks" / "soh"
        assert path.is_file()


@pytest.mark.parametrize("body_id", list(load_registry()))
def test_the_generic_notebook_shows_every_satellite(body_id, atlas):
    check(run(atlas, body_id), body_id, atlas)


def check(figure, body_id, atlas):
    assert figure.model["bodyId"] == body_id
    assert figure.model["kind"] == "soh"
    assert figure.model["snapshot"] == atlas.snapshot
    assert figure.atlas is atlas
    assert all(row["body"] == body_id for row in figure.model["soh"]["rows"])
    body = next(body for body in figure.model["soh"]["bodies"] if body["id"] == body_id)
    assert body["name"] in figure.model["title"]


def test_the_generic_notebook_reads_a_numeric_body_argument_as_text(atlas, monkeypatch):
    # `marimo edit notebooks/soh/generic/notebook.py -- --body 60133`
    monkeypatch.setattr("sys.argv", [str(SOH_NOTEBOOK), "--body", "60133"])
    app = runpy.run_path(str(SOH_NOTEBOOK))["app"]
    _, defs = app.run(defs={"atlas": atlas, "soh_data": collection(atlas)})
    assert defs["body_id"] == "60133"
    assert defs["dashboard"].model["bodyId"] == "60133"


def test_ground_systems_keep_the_generic_soh_notebook(atlas):
    data = collection(atlas)
    body = next(body for body in data["bodies"] if body["kind"] == "ground")
    assert body["id"] not in load_registry()
    assert run(atlas, body["id"], data).model["bodyId"] == body["id"]
