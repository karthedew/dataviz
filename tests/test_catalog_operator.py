"""Catalog review is local. The Huron API contract runs in scripts/catalog/check_huron.py."""

from types import SimpleNamespace

import pytest

from scripts.catalog import huron, inventory


def test_preview_includes_every_study_and_published_algorithm(monkeypatch):
    monkeypatch.setattr(inventory, "Atlas", lambda: pytest.fail("opened storage"))
    preview = inventory.inventory(offline=True)
    with pytest.raises(ValueError, match="live Polaris"):
        huron.review(preview, {})
    prefix = "constellation_atlas/"
    for slug, study in inventory.PAGES.items():
        for group in study.sources:
            assert slug in preview["assets"][prefix + group]["metadata"]["keywords"]
        for event in study.events:
            assert (
                preview["assets"][prefix + event.group]["metadata"]["category"]
                == "events"
            )
    for algorithm in inventory.load_algorithms():
        doc = algorithm.catalog_entry(dict.fromkeys(inventory.SOURCES))
        key = prefix + doc["group"]
        assert preview["assets"][key]["metadata"]["category"] == "models"
        assert {
            edge["target"]
            for edge in preview["relationships"]
            if edge["source"] == key and edge["relation"] == "derived_from"
        } == {prefix + group for group in doc["inputs"].values()}
    sources, issues = inventory.load(inventory.ROOT)
    assert not issues
    assert set(preview["repositories"]) == {"constellation_atlas"} | {
        f"constellation_source_{name}" for name in sources.sources
    }
    for candidates in inventory.SOURCES.values():
        for dataset in candidates:
            assert "constellation_source_" + dataset in preview["assets"]


def test_live_inventory_pins_only_real_groups_and_checks_model_inputs(monkeypatch):
    class Groups(dict):
        pass

    groups = Groups(storms={"storm": []}, operations={})
    groups.attrs = {"inputs": {"storms": "storm-hash", "operations": "private"}}
    algorithm = next(
        a for a in inventory.load_algorithms() if a.manifest["id"] == "storm_detection"
    )
    model = algorithm.catalog_entry(groups.attrs["inputs"])
    groups[model["group"]] = {}
    monkeypatch.setattr(inventory.zarr, "open_group", lambda *args, **kwargs: groups)
    pins = {"noaa_glm": "source-snapshot", "_state": "private"}
    atlas = SimpleNamespace(
        session=SimpleNamespace(store=None),
        snapshot="atlas-snapshot",
        publication={
            "live": True,
            "published": "today",
            "end": "yesterday",
            "source_snapshots": pins,
        },
        products=lambda: [model],
    )

    def fake_lake(*, pins):
        assert pins == atlas.publication["source_snapshots"]
        return SimpleNamespace(
            pins=pins,
            info=lambda name: SimpleNamespace(rows=int(name == "noaa_glm/flashes")),
        )

    monkeypatch.setattr(inventory, "Atlas", lambda: atlas)
    monkeypatch.setattr(inventory, "Lake", fake_lake)
    empty = SimpleNamespace(
        lookup_branch=lambda branch: "empty",
        lookup_snapshot=lambda pin: SimpleNamespace(parent_id=None),
    )
    monkeypatch.setattr(inventory.polaris, "repository", lambda name: empty)
    for key, value in {
        "CONSTELLATION_INSIGHTS_STORAGE": "polaris",
        "POLARIS_REALM": "trial",
        "NAMESPACE": "demo",
        "CATALOG": "science",
        "CONSTELLATION_INSIGHTS_PREFIX": "test",
    }.items():
        monkeypatch.setenv(key, value)
    doc = inventory.inventory(offline=False)
    assert doc["snapshots"] == {
        "test_atlas": "atlas-snapshot",
        "test_source_noaa_glm": "source-snapshot",
        **dict.fromkeys(doc["empty_repositories"], "empty"),
    }
    assert len(doc["empty_repositories"]) == 15
    assert set(doc["assets"]) == {
        "test_atlas/storms",
        "test_atlas/" + model["group"],
        "test_source_noaa_glm/flashes",
    }
    assert {(e["relation"], e["target"]) for e in doc["relationships"]} == {
        ("derived_from", "test_atlas/storms"),
        ("related", "test_source_noaa_glm/flashes"),
    }
    monkeypatch.setattr(inventory.polaris, "repository", lambda name: None)
    with pytest.raises(LookupError, match="missing source repository"):
        inventory.inventory(False)
    groups.attrs["inputs"]["storms"] = "changed"
    with pytest.raises(ValueError, match="Invalid input"):
        inventory.inventory(False)
    groups["storms"].clear()
    with pytest.raises(ValueError, match="event tag"):
        inventory.inventory(False)
    atlas.publication["live"] = False
    with pytest.raises(ValueError, match="live Airflow"):
        inventory.inventory(False)


def test_grants_only_describe_reviewed_science():
    doc = inventory.inventory(True)
    site = {"realm": "Trial", "native_catalog": "science", "native_namespace": "demo"}
    doc.update(
        site,
        origin="polaris",
        publication={"live": True},
        snapshots=dict.fromkeys(doc["repositories"], "pin"),
    )
    target = {**site, "role": "metadata", "approved_repositories": doc["repositories"]}
    huron.review(doc, target)
    plan = huron.grants(target)
    assert [step["method"] for step in plan[:2]] == ["POST", "PUT"]
    grants = [step["body"]["grant"] for step in plan[2:]]
    assert {g["privilege"] for g in grants} == {
        "NAMESPACE_LIST",
        "TABLE_LIST",
        "NAMESPACE_READ_PROPERTIES",
        "TABLE_READ_PROPERTIES",
    }
    assert all(g["namespace"] == ["demo"] for g in grants if g["type"] != "catalog")
    assert (
        sorted(g["tableName"] for g in grants if g["type"] == "table")
        == doc["repositories"]
    )
    with pytest.raises(ValueError, match="deployment"):
        huron.review(doc, target | {"realm": "other"})
    for invalid in ("constellation_runs", "constellation_state", "another_atlas"):
        with pytest.raises(ValueError, match="repositories"):
            huron.review(
                doc, target | {"approved_repositories": [*doc["repositories"], invalid]}
            )
    with pytest.raises(ValueError, match="dedicated"):
        huron.grants(target | {"role": "ALL"})
    doc["snapshots"].clear()
    with pytest.raises(ValueError, match="snapshot"):
        huron.review(doc, target)


def test_namespace_approvals_and_metadata_grants():
    from scripts.catalog import layout, site

    target = site.plan("trial")
    doc = inventory.organization_inventory(True)
    doc.update(
        {k: target[k] for k in ("realm", "native_catalog", "native_namespace")},
        origin="polaris",
        publication={"live": True},
        snapshots=dict.fromkeys(doc["repositories"], "pin"),
    )
    huron.review(doc, target)
    grants = [s["body"]["grant"] for s in huron.grants(target)[2:]]
    assert grants[0] == {"type": "catalog", "privilege": "NAMESPACE_LIST"}
    for privilege in ("TABLE_LIST", "NAMESPACE_READ_PROPERTIES"):
        assert {
            ".".join(g["namespace"]) for g in grants if g["privilege"] == privilege
        } == set(layout.namespaces())
    paths = layout.repositories()
    assert {
        g["tableName"]: g["namespace"]
        for g in grants
        if g["privilege"] == "TABLE_READ_PROPERTIES"
    } == {k: v for k, v in paths.items() if k not in layout.OPERATIONS}
    with pytest.raises(ValueError, match="exclude operations"):
        huron.grants(target | {"approved_repositories": list(paths)})

    identities = target["namespace_identities"]
    roles = target["detail_roles"]
    for changes in (
        {"namespace_identities": identities | {"extra": "extra"}},
        {"namespace_identities": identities | {"nasa": identities["noaa"]}},
        {"namespace_identities": {k: v for k, v in identities.items() if k != "noaa"}},
        {"detail_roles": {}},
        {"detail_roles": roles | {"noaa.goes-r": target["role"]}},
        {"detail_roles": roles | {"noaa.goes-r": "ALL"}},
        {
            "repository_namespaces": paths
            | {"constellation_source_noaa_glm": ["noaa.goes-r"]}
        },
        {"repository_namespaces": paths | {"constellation_atlas": ["operations"]}},
    ):
        with pytest.raises(ValueError):
            huron.grants(target | changes)
    with pytest.raises(ValueError, match="differ"):
        huron.review(doc | {"repository_namespaces": {}}, target)
    with pytest.raises(ValueError, match="satellite namespace"):
        huron.review(doc | {"satellite_assets": {"unknown.group.sat": {}}}, target)
    path, assets = next(iter(doc["satellite_assets"].items()))
    with pytest.raises(ValueError, match="satellite asset"):
        fake = {"constellation_state/private": next(iter(assets.values()))}
        huron.review(doc | {"satellite_assets": {path: fake}}, target)
