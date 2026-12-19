"""Every enabled satellite has an executable, independently editable SOH notebook."""

import runpy

import icechunk as ic
import pytest

from constellation_insights import catalog, cli, registry
from constellation_insights.catalog import PAGES, ROOT, routes, soh_routes
from constellation_insights.health import collection
from constellation_insights.registry import load_registry
from constellation_insights.store import Atlas


@pytest.fixture(scope="module")
def atlas():
    return Atlas(ic.Repository.create(ic.in_memory_storage()))


def test_satellite_notebooks_cover_enabled_registry_separately_from_science():
    registry = load_registry()
    notebooks = soh_routes()
    assert set(notebooks) == set(registry)
    assert len(set(notebooks.values())) == len(registry)
    assert not set(notebooks) & set(load_registry(enabled=False))
    assert not set(notebooks) & set(PAGES)
    assert not set(notebooks.values()) & set(routes().values())
    for path in notebooks.values():
        assert path.parent == ROOT / "notebooks" / "soh"
        assert path.is_file()


@pytest.mark.parametrize("body_id", list(load_registry()))
def test_each_satellite_notebook_opens_on_the_selected_snapshot(body_id, atlas):
    app = runpy.run_path(str(soh_routes()[body_id]))["app"]
    _, definitions = app.run(defs={"atlas": atlas})
    figure = definitions["dashboard"]
    assert definitions["body_id"] == body_id
    assert figure.model["bodyId"] == body_id
    assert figure.model["kind"] == "soh"
    assert figure.model["snapshot"] == atlas.snapshot
    assert figure.atlas is atlas
    assert all(row["body"] == body_id for row in figure.model["soh"]["rows"])
    body = next(body for body in figure.model["soh"]["bodies"] if body["id"] == body_id)
    assert body["name"] in figure.model["title"]


def test_server_executes_the_selected_editable_notebook(tmp_path, monkeypatch, atlas):
    path = tmp_path / "notebooks" / "soh" / "custom_soh.py"
    path.parent.mkdir(parents=True)
    source = soh_routes()["60133"].read_text()
    source = source.replace(
        "dashboard = plots.soh(atlas, body_id, data=soh_data)",
        "dashboard = plots.soh(atlas, body_id, data=soh_data)\n"
        '    dashboard.model["title"] = "Edited satellite notebook"',
    )
    path.write_text(source)
    satellites = load_registry()
    satellites["60133"]["name"] = "Renamed satellite"
    satellites["60133"]["soh_notebook"] = "notebooks/soh/custom_soh.py"
    monkeypatch.setattr(
        registry, "load_registry", lambda: {"60133": satellites["60133"]}
    )
    monkeypatch.setattr(catalog, "ROOT", tmp_path)
    data = collection(atlas)
    figure = cli.run_soh_notebook(atlas, "60133", data=data)
    assert figure.model["title"] == "Edited satellite notebook"
    assert figure.model["snapshot"] == atlas.snapshot
    assert figure.model["soh"]["bodies"] is data["bodies"]


def test_missing_configured_notebook_is_reported_instead_of_using_generic(monkeypatch):
    monkeypatch.setattr(
        registry,
        "load_registry",
        lambda: {
            "60133": {"name": "GOES-19", "soh_notebook": "notebooks/soh/missing.py"}
        },
    )
    with pytest.raises(FileNotFoundError, match="60133.*notebooks/soh/missing.py"):
        soh_routes()


def test_unconfigured_satellite_uses_generic_notebook(monkeypatch):
    monkeypatch.setattr(
        registry, "load_registry", lambda: {"60133": {"name": "GOES-19"}}
    )
    assert soh_routes() == {"60133": ROOT / "notebooks" / "soh.py"}


def test_ground_systems_keep_the_generic_soh_notebook(atlas):
    data = collection(atlas)
    body = next(body for body in data["bodies"] if body["kind"] == "ground")
    assert body["id"] not in soh_routes()
    assert (
        cli.run_soh_notebook(atlas, body["id"], data=data).model["bodyId"] == body["id"]
    )
