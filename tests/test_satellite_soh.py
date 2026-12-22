"""Every enabled satellite has its own State of Health notebook. The weekly page
runs one generic notebook for all of them. test_soh_notebooks.py runs the others."""

import icechunk as ic
import pytest

from constellation_insights.cli import legacy as cli
from constellation_insights.config.catalog import PAGES, ROOT, SOH_NOTEBOOK, routes
from constellation_insights.config.registry import load_registry
from constellation_insights.science.health import collection
from constellation_insights.storage.store import Atlas


@pytest.fixture(scope="module")
def atlas():
    return Atlas(ic.Repository.create(ic.in_memory_storage()))


def test_satellite_notebooks_cover_enabled_registry_separately_from_science():
    registry = load_registry()
    notebooks = {id: ROOT / sat["soh_notebook"] for id, sat in registry.items()}
    assert len(set(notebooks.values())) == len(registry)
    assert not set(notebooks) & set(load_registry(enabled=False))
    assert not set(notebooks) & set(PAGES)
    assert not {*notebooks.values(), SOH_NOTEBOOK} & set(routes().values())
    for path in (*notebooks.values(), SOH_NOTEBOOK):
        assert path.parent.parent == ROOT / "notebooks" / "soh"
        assert path.is_file()


@pytest.mark.parametrize("body_id", list(load_registry()))
def test_the_weekly_page_shows_every_satellite_with_the_generic_notebook(
    body_id, atlas
):
    check(cli.run_soh_notebook(atlas, body_id), body_id, atlas)


def check(figure, body_id, atlas):
    assert figure.model["bodyId"] == body_id
    assert figure.model["kind"] == "soh"
    assert figure.model["snapshot"] == atlas.snapshot
    assert figure.atlas is atlas
    assert all(row["body"] == body_id for row in figure.model["soh"]["rows"])
    body = next(body for body in figure.model["soh"]["bodies"] if body["id"] == body_id)
    assert body["name"] in figure.model["title"]


def test_server_executes_the_editable_generic_notebook(tmp_path, monkeypatch, atlas):
    path = tmp_path / "notebook.py"
    source = SOH_NOTEBOOK.read_text()
    edited = source.replace(
        "dashboard = plots.soh(atlas, body_id, data=soh_data)",
        "dashboard = plots.soh(atlas, body_id, data=soh_data)\n"
        '    dashboard.model["title"] = "Edited satellite notebook"',
    )
    assert edited != source
    path.write_text(edited)
    monkeypatch.setattr(cli, "SOH_NOTEBOOK", path)
    data = collection(atlas)
    figure = cli.run_soh_notebook(atlas, "60133", data=data)
    assert figure.model["title"] == "Edited satellite notebook"
    assert figure.model["snapshot"] == atlas.snapshot
    assert figure.model["soh"]["bodies"] is data["bodies"]


def test_the_generic_notebook_reads_a_numeric_body_argument_as_text(atlas, monkeypatch):
    # `marimo edit notebooks/soh/generic/notebook.py -- --body 60133`
    import runpy

    monkeypatch.setattr("sys.argv", [str(SOH_NOTEBOOK), "--body", "60133"])
    app = runpy.run_path(str(SOH_NOTEBOOK))["app"]
    _, defs = app.run(defs={"atlas": atlas, "soh_data": collection(atlas)})
    assert defs["body_id"] == "60133"
    assert defs["dashboard"].model["bodyId"] == "60133"


def test_ground_systems_keep_the_generic_soh_notebook(atlas):
    data = collection(atlas)
    body = next(body for body in data["bodies"] if body["kind"] == "ground")
    assert body["id"] not in load_registry()
    assert (
        cli.run_soh_notebook(atlas, body["id"], data=data).model["bodyId"] == body["id"]
    )
