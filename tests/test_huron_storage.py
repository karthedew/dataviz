"""Use reviewed Huron routes, one audience and scoped Icechunk leases."""

import json
import time
from urllib.parse import parse_qs

import pytest

from constellation_insights.storage import huron, polaris


@pytest.fixture
def site(tmp_path, monkeypatch):
    file = tmp_path / "reviewed.json"
    route = {
        "catalog": "lakehouse",
        "realm": "Raw",
        "namespace": "demo",
        "binding_fingerprint": "a" * 64,
        "repositories": ["constellation_atlas"],
        "operational_repositories": ["constellation_state", "constellation_runs"],
        "prefix": "constellation",
    }
    file.write_text(json.dumps({"verified": True, "route": route, "changes": []}))
    env = {
        "POLARIS_URL": "https://catalog.example",
        "S3_ENDPOINT": "https://objects.example",
        "HURON_TOKEN_URL": "https://company.example/token",
        "HURON_CLIENT_ID": "dashboard",
        "HURON_CLIENT_SECRET": "client",
        "CONSTELLATION_INSIGHTS_CATALOG": str(file),
        "CONSTELLATION_INSIGHTS_AUTH": "huron",
    }
    monkeypatch.setattr(polaris, "_settings", lambda: env)
    return env


def test_resolve_only_the_reviewed_scope(site):
    assert huron.resolve(site, "atlas")[0]["CATALOG"] == "lakehouse"
    with pytest.raises(LookupError):
        huron.resolve(site, "state")
    assert (
        huron.resolve(site | {"CONSTELLATION_INSIGHTS_WORKLOAD": "writer"}, "state")[1]
        == "constellation_state"
    )
    for field, other in [
        ("POLARIS_REALM", "other"),
        ("S3_ENDPOINT", "http://remote"),
        ("CONSTELLATION_INSIGHTS_CATALOG", ""),
        ("CONSTELLATION_INSIGHTS_AUTH", "typo"),
    ]:
        with pytest.raises(ValueError):
            huron.resolve(site | {field: other}, "atlas")


def test_huron_rechecks_access_on_renewal(site, monkeypatch):
    calls = []
    location = "s3://warehouse/demo/constellation_atlas/"
    grant = {
        "prefix": location,
        "config": {
            "s3.access-key-id": "access",
            "s3.secret-access-key": "key",
            "s3.session-token": "session",
            "s3.session-token-expires-at-ms": str(int(time.time() * 1000) + 9000),
            "client.region": "test",
        },
    }

    def respond(req):
        calls.append(req.selector)
        if req.selector == "/token":
            assert parse_qs(req.data.decode())["grant_type"] == ["client_credentials"]
            return {"access_token": "company"}
        assert req.get_header("Authorization") == "Bearer company"
        assert req.get_header("Polaris-realm") == "Raw"
        assert req.get_method() == "GET"
        return {"storage-access-configs": [grant], "repository": {"location": location}}

    def storage(**kwargs):
        return kwargs["get_credentials"]

    monkeypatch.setattr(huron, "request_json", respond)
    monkeypatch.setattr(polaris.ic, "s3_storage", storage)
    monkeypatch.setattr(polaris.ic.Repository, "open", lambda storage: storage)
    credentials = polaris.repository("atlas")
    assert credentials().access_key_id == "access"
    assert credentials().access_key_id == "access"
    assert calls[0] == calls[2] == "/token"
    assert calls[1].endswith("/constellation_atlas?access-mode=read")
    assert calls[3].endswith("/constellation_atlas/credentials?access-mode=read")
    site["CONSTELLATION_INSIGHTS_AUTH"] = "polaris"
    with pytest.raises(ValueError, match="route changed"):
        credentials()
    assert len(calls) == 4
    site["CONSTELLATION_INSIGHTS_AUTH"] = "huron"
    grant["prefix"] = "s3://warehouse/unrelated/"
    with pytest.raises(ValueError, match="lease"):
        credentials()
    grant["prefix"] = location
    grant["config"]["s3.session-token-expires-at-ms"] = str(
        int(time.time() * 1000) + 60000
    )
    with pytest.raises(ValueError, match="lease"):
        credentials()


def test_install_only_verified_route_and_keep_admin_data_out_of_dags(site, tmp_path):
    from pathlib import Path

    from scripts.install_dags import install

    report = Path(site["CONSTELLATION_INSIGHTS_CATALOG"])
    metadata = json.loads(report.read_text())
    route = metadata["route"]
    metadata.update(binding_fingerprint=route["binding_fingerprint"], private="omitted")
    route["operational_repositories"].sort()
    report.write_text(json.dumps(metadata))
    with pytest.raises(ValueError, match="inventory"):
        install(tmp_path, report)
    for p in Path("sources").glob("*/source.toml"):
        route["repositories"].append(f"constellation_source_{p.parent.name}")
    route["repositories"].sort()
    report.write_text(json.dumps(metadata))
    install(tmp_path, report)
    deployed = tmp_path / "constellation" / "catalog.json"
    assert "omitted" not in deployed.read_text()
    site["CONSTELLATION_INSIGHTS_CATALOG"] = str(deployed)
    assert huron.resolve(site, "atlas")[1] == "constellation_atlas"
    with pytest.raises(PermissionError, match="writer"):
        polaris.repository("atlas", write=True)
    with pytest.raises(ValueError, match="--catalog"):
        install(tmp_path)
