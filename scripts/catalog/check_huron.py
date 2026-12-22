"""Run with pytest in the Huron checkout's environment, from the dataviz root."""

import asyncio
import json
import os
import subprocess
from dataclasses import replace

import httpx
import pytest
from huron.applications.api.readers import ReaderSettings
from huron.applications.cli.client import ApiClient
from huron.applications.decisions.models import DecisionConfig
from huron.core.lake.native import NativeDetail, NativePage
from huron.core.lake.native.operations import NativeMetadata
from tests.support.api import service

from scripts.catalog import layout
from scripts.catalog.decisions import decisions
from scripts.catalog.huron import reconcile
from scripts.catalog.site import plan


@pytest.fixture
def site():
    # Exercise the real sync CLI client, routes and in-memory metastore. Only
    # in-process requests to the test service can pass through this transport.
    with asyncio.Runner() as runner:

        def pulse():
            runner.get_loop().call_later(0.001, pulse)

        pulse()  # Also progress ASGI worker replies in sandboxes without sockets.
        context = service(polaris_enabled=True)
        svc = runner.run(context.__aenter__())
        try:

            def forward(request):
                assert request.url.host == "huron.test"
                result = runner.run(svc.client.send(request))
                return httpx.Response(
                    result.status_code, headers=result.headers, content=result.content
                )

            with httpx.Client(transport=httpx.MockTransport(forward)) as client:
                login = runner.run(svc.token("alice"))
                api = ApiClient(client, "http://huron.test", lambda: login)
                api.post(
                    "/api/v1/organizations", json={"name": "constellation-insights"}
                )
                yield api, svc.runtime
        finally:
            runner.run(context.__aexit__(None, None, None))


class MockPolaris:
    def __init__(self, repositories):
        self.names = tuple(repositories) + ("constellation_runs", "other")

    async def listing(self, target, kind, limit, token):
        assert kind == "icechunk" and target.namespace == ("demo",)
        return NativePage(self.names)

    async def detail(self, target, kind, name):
        assert name not in {"constellation_runs", "other"}
        return NativeDetail(name)


def _inventory(address, *options):
    # Use the actual declared science inventory, with simulated storage pins.
    doc = json.loads(
        subprocess.check_output(
            [
                ".venv/bin/python",
                "-B",
                "-m",
                "scripts.catalog.inventory",
                "--offline",
                *options,
            ],
            env={**os.environ, "PYTHONPATH": "src:."},
        )
    )
    doc.update(
        address,
        origin="polaris",
        publication={"live": True},
        snapshots=dict.fromkeys(doc["repositories"], "snapshot"),
    )
    return doc


def test_catalog_and_approvals(site, monkeypatch):
    api, runtime = site
    address = {"realm": "Test", "native_catalog": "science", "native_namespace": "demo"}
    doc = _inventory(address)
    target = {
        **address,
        "catalog_identity": "catalog-id",
        "namespace_identity": "namespace-id",
        "client_id": "trial",
        "role": "metadata",
        "approved_repositories": doc["repositories"],
    }
    preview = reconcile(api, doc, target)
    assert preview["binding"] is None and preview["changes"]
    assert list(api.pages("/api/v1/catalogs")) == []

    report = reconcile(api, doc, target, apply=True)
    assert report["changes"] == preview["changes"]
    assert report["assets"].keys() == doc["assets"].keys()
    target["binding"] = report["binding"]
    assert reconcile(api, doc, target, apply=True)["changes"] == []
    stale = target["binding"] | {"revision": 100}
    with pytest.raises(ValueError, match="revision"):
        reconcile(api, doc, target | {"binding": stale}, apply=True)
    with pytest.raises(ValueError, match="replace"):
        reconcile(api, doc, target | {"namespace_identity": "other"}, apply=True)

    profile = ReaderSettings.model_validate(report["polaris_readers"][0])
    monkeypatch.setenv(profile.client_secret_env, "test-only")
    runtime.polaris_http = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: pytest.fail("network"))
    )
    client = MockPolaris(doc["repositories"])
    reader = replace(profile.reader(runtime.polaris_http), client=client)
    runtime.native = NativeMetadata(runtime.store, runtime.clock, True, (reader,))
    report = reconcile(api, doc, target, verify=True)
    route = report["route"]
    assert route["operational_repositories"] == [
        "constellation_runs",
        "constellation_state",
    ]
    assert route["repositories"] == doc["repositories"]
    client.names = client.names[1:]
    with pytest.raises(ValueError, match="listing"):
        reconcile(api, doc, target, verify=True)

    names = route["repositories"] + route["operational_repositories"]
    registrations = [
        {
            "name": name,
            "registration_id": str(9007199254740993 + i),
            "location": f"s3://trial/demo/{name}/",
        }
        for i, name in enumerate(names)
    ]
    evidence = {
        "instance_id": route["instance_id"],
        "deployment": "lakehouse",
        "realm": "Test",
        "catalog": "science",
        "namespace": ["demo"],
        "binding_fingerprint": report["binding_fingerprint"],
        "audience": "trial-tools",
        "client_ids": ["writer", "reader"],
        "registrations": registrations,
    }
    rendered = decisions(report, evidence).model_dump_json()
    config = DecisionConfig.model_validate_json(rendered)
    assert len(config.registrations) == 19
    assert config.registrations[0].registration_id == "9007199254740993"
    paths = {name: ["demo"] for name in names}
    mapped = report | {"route": route | {"repository_namespaces": paths}}
    assert decisions(mapped, evidence) == config
    paths["constellation_state"] = ["operations"]
    with pytest.raises(ValueError, match="one verified native namespace"):
        decisions(mapped, evidence)
    for change in (
        {"instance_id": "other"},
        {"binding_fingerprint": "0" * 64},
        {"deployment": "other"},
        {"catalog": "other"},
        {"namespace": ["elsewhere"]},
        {"registrations": registrations[:-1]},
        {"client_ids": []},
        {"audience": ""},
    ):
        with pytest.raises(ValueError):
            decisions(report, evidence | change)
    for duplicate in ("registration_id", "location"):
        first = registrations[0] | {duplicate: registrations[1][duplicate]}
        with pytest.raises(ValueError):
            decisions(report, evidence | {"registrations": [first, *registrations[1:]]})
    with pytest.raises(ValueError, match="binding"):
        decisions(report | {"binding": stale}, evidence)


def test_organization_namespaces(site, monkeypatch):
    api, runtime = site
    target = plan(api.get("/healthz", auth=False)["instance_id"]) | {
        "client_id": "trial"
    }
    address = {k: target[k] for k in ("realm", "native_catalog", "native_namespace")}
    doc = _inventory(address, "--organization")
    tree = layout.namespaces()
    paths = layout.repositories()
    assert len(paths) == 19 and len(tree) == 32
    preview = reconcile(api, doc, target)
    assert preview["changes"] and not preview["polaris_readers"]
    assert list(api.pages("/api/v1/catalogs")) == []

    report = reconcile(api, doc, target, apply=True)
    assert report["changes"] == preview["changes"]
    assert report["route"]["repository_namespaces"] == paths
    assert (
        report["bindings"].keys() == report["binding_fingerprints"].keys() == set(tree)
    )
    assert report["binding"] == report["bindings"]["products"]
    assert report["binding_fingerprint"] == report["binding_fingerprints"]["products"]
    assert report["assets"].keys() == doc["assets"].keys()
    assert report["satellite_assets"].keys() == doc["satellite_assets"].keys()
    for path, selectors in report["satellite_assets"].items():
        assert selectors.keys() == doc["satellite_assets"][path].keys()
        assert set(selectors.values()).isdisjoint(report["assets"].values())
        for key, source in selectors.items():
            (link,) = api.pages(f"/api/v1/assets/{source}/relationships")
            owner = ".".join(paths[doc["assets"][key]["reference"]])
            assert link["source_id"] == source
            assert link["relation"] == "related"
            assert link["target_id"] == report["assets"][key]
            assert link["evidence"].endswith(f"in {owner}.")
    base = f"/api/v1/catalogs/{layout.CATALOG}/namespaces"
    for path in tree:
        ids = {row["id"] for row in api.pages(f"{base}/{path}/assets")}
        canonical = {
            uid
            for key, uid in report["assets"].items()
            if paths[doc["assets"][key]["reference"]] == path.split(".")
        }
        assert ids == canonical | set(report["satellite_assets"].get(path, {}).values())
    edge = next(
        e
        for e in doc["relationships"]
        if e["source"].startswith("constellation_atlas/")
        and e["target"].startswith("constellation_source_")
    )
    source = report["assets"][edge["source"]]
    assert any(
        r["target_id"] == report["assets"][edge["target"]]
        for r in api.pages(f"/api/v1/assets/{source}/relationships")
    )
    target["bindings"] = report["bindings"]
    assert reconcile(api, doc, target)["changes"] == []
    assert reconcile(api, doc, target, apply=True)["changes"] == []
    stale = dict(report["bindings"])
    leaf = "noaa.goes-r.goes-19"
    stale[leaf] = stale[leaf] | {"revision": 100}
    with pytest.raises(ValueError, match="revision"):
        reconcile(api, doc, target | {"bindings": stale}, apply=True)

    profile = ReaderSettings.model_validate(report["polaris_readers"][0])
    assert len(profile.namespaces) == len(tree)
    monkeypatch.setenv(profile.client_secret_env, "test-only")
    runtime.polaris_http = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: pytest.fail("network"))
    )
    reader = profile.reader(runtime.polaris_http)
    listed = set()
    described = set()
    native_names = {
        path: [name for name, parts in paths.items() if path.split(".") == parts]
        for path in tree
    }

    class Polaris:
        def __init__(self, verifier=None):
            self.verifier = verifier

        async def listing(self, target, kind, limit, token):
            assert kind == "icechunk" and self.verifier is None
            path = ".".join(target.namespace)
            listed.add(path)
            return NativePage((*native_names[path], "other"))

        async def detail(self, target, kind, name):
            if kind == "namespace":
                path = ".".join((*target.namespace, name))
                assert path in tree
                assert self.verifier == (path if target.namespace else None)
            else:
                assert self.verifier is None and kind == "icechunk"
                assert (
                    name in doc["repositories"]
                    and list(target.namespace) == paths[name]
                )
                described.add(name)
            return NativeDetail(name)

    approvals = []
    for ns in reader.namespaces:
        path = ".".join(ns.target.namespace)
        if "." in path:
            assert ns.verifier is not None
            ns = replace(ns, verifier=Polaris(path))
        approvals.append(ns)
    reader = replace(reader, namespaces=tuple(approvals), client=Polaris())
    runtime.native = NativeMetadata(runtime.store, runtime.clock, True, (reader,))
    verified = reconcile(api, doc, target, verify=True)
    assert verified["verified"] and verified["route"] == report["route"]
    with pytest.raises(ValueError, match="one verified native namespace"):
        decisions(verified, {})
    assert listed == set(tree)
    assert described == set(doc["repositories"]) and len(described) == 17
    native_names["noaa.goes-r"].pop()
    with pytest.raises(ValueError, match="listing.*noaa.goes-r"):
        reconcile(api, doc, target, verify=True)
