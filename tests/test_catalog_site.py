"""Check catalog ownership, grant scope and storage routing without a live site."""

import json
from collections import defaultdict
from urllib.parse import quote

import pytest

from constellation_insights.storage import huron, polaris
from scripts.catalog import layout, site


class Management:
    def __init__(self):
        self.rows = {}
        self.grants = defaultdict(list)
        self.principals = set()

    def request(self, method, path, body=None, missing=()):
        if method == "GET":
            if path.endswith("/grants"):
                return {"grants": self.grants[path]}
            if path.endswith("/principals"):
                return {"principals": []}
            if path.endswith(("/principal-roles", "/catalog-roles/earth-observations")):
                return self.rows.get(path, {"roles": []})
            assert 404 in missing or path in self.rows
            return self.rows.get(path)
        if method == "POST":
            if path == f"{site.MGMT}/catalogs":
                assert site.CAT not in self.rows
                self.rows[site.CAT] = body["catalog"]
            elif path == site.NAMESPACES:
                key = path + "/" + "%1F".join(body["namespace"])
                if len(body["namespace"]) > 1:
                    assert key.rsplit("%1F", 1)[0] in self.rows
                assert key not in self.rows
                self.rows[key] = body
            elif path.endswith("/icechunk-repositories"):
                key = path + "/" + body["name"]
                assert key not in self.rows
                self.rows[key] = {"repository": body}
            elif path.endswith("/principals"):
                name = body["principal"]["name"]
                assert name not in self.principals
                self.principals.add(name)
                self.rows[path + "/" + name] = {"clientId": name}
                return {
                    "credentials": {
                        "clientId": name,
                        "clientSecret": f"generated-{name}",
                    }
                }
            else:
                assert path.endswith(("/principal-roles", "/catalog-roles"))
        else:
            assert method == "PUT"
            if "grant" in body:
                self.grants[path].append(body["grant"])
            else:
                assert set(body) in ({"catalogRole"}, {"principalRole"})


def test_workstation_migration_owns_one_catalog_and_never_changes_source(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(site, "PRIVATE", tmp_path)
    target = site.plan("installation")
    api = Management()
    for _ in range(2):
        site.provision(api, target, "us-east-1")
        site.register(api, target, layout.destination())
        site.clients(api, target, "us-east-1")
    assert len(api.principals) == 3
    assert len(target["namespace_identities"]) == 32
    assert len(layout.satellites()) == 10
    assert all("/demo/" not in path for path in api.rows)
    assert api.rows[site.CAT]["storageConfigInfo"]["allowedLocations"] == [
        "s3://constellation-insights/earth-observations/"
    ]
    assert not any(
        "generated-" in path.read_text() for path in [tmp_path / "target.json"]
    )
    for file in tmp_path.iterdir():
        assert file.stat().st_mode & 0o077 == 0
    for job in ("reader", "writer"):
        settings = site.settings(tmp_path / f"{job}.env")
        assert settings["POLARIS_REALM"] == "datalake"
        grants = api.grants[f"{site.ROLES}/{settings['POLARIS_CLIENT_ID']}/grants"]
        assert {g["tableName"] for g in grants if g["type"] == "table"} == set(
            layout.repositories()
        ) - (set() if job == "writer" else set(layout.OPERATIONS))
        assert any(g["privilege"] == "TABLE_WRITE_DATA" for g in grants) == (
            job == "writer"
        )
    metadata_grants = api.grants[f"{site.ROLES}/{target['role']}/grants"]
    assert len([g for g in metadata_grants if g["type"] == "table"]) == 17
    assert not any(g["privilege"].endswith("_DATA") for g in metadata_grants)
    with pytest.raises(ValueError, match="different identity"):
        site.provision(api, site.plan("installation"), "us-east-1")
    api.rows[site.NAMESPACES + "/noaa%1Fgoes-r"]["properties"]["location"] = (
        "s3://other/"
    )
    with pytest.raises(ValueError, match="noaa.goes-r"):
        site.provision(api, target, "us-east-1")


def test_abort_unexpected_reader_access_or_registration():
    api = Management()
    target = site.plan("installation")
    api.grants[f"{site.ROLES}/reader/grants"] = [
        {"type": "catalog", "privilege": "CATALOG_MANAGE_CONTENT"}
    ]
    with pytest.raises(ValueError, match="Unexpected Polaris grants"):
        site.assign(api, "reader", "reader", site.data_grants(target, False))
    api.rows[f"{site.ROLES}/writer/principal-roles"] = {
        "roles": [{"name": "unrelated"}]
    }
    with pytest.raises(ValueError, match="Unexpected Polaris assignment"):
        site.assign(api, "writer", "writer", site.data_grants(target, True))
    site.register(api, target, layout.destination())
    key = (
        site.endpoint(layout.CATALOG, ["noaa", "goes-r"])
        + "/constellation_source_noaa_glm"
    )
    api.rows[key]["repository"]["location"] = "s3://other/where/"
    with pytest.raises(ValueError, match="conflict"):
        site.register(api, target, layout.destination())


def test_source_address_is_checked_before_copy():
    api = Management()
    for name in layout.repositories():
        api.rows[site.endpoint("lakehouse", ["demo"]) + "/" + name] = {
            "repository": {"name": name, "location": f"s3://lakehouse/demo/{name}/"}
        }
    assert len(site.source_manifest(api)["registrations"]) == 19
    next(iter(api.rows.values()))["repository"]["name"] = "other"
    with pytest.raises(ValueError, match="source registration"):
        site.source_manifest(api)


def test_nested_namespace_survives_install_and_read_only_discovery(
    tmp_path, monkeypatch
):
    route = {
        "realm": layout.REALM,
        "catalog": layout.CATALOG,
        "namespace": "products",
        "binding_fingerprint": "b" * 64,
        "prefix": "constellation",
        "repositories": sorted(set(layout.repositories()) - set(layout.OPERATIONS)),
        "operational_repositories": list(layout.OPERATIONS),
        "repository_namespaces": layout.repositories(),
    }
    file = tmp_path / "report.json"

    def project():
        file.write_text(
            json.dumps(
                {
                    "verified": True,
                    "route": route,
                    "changes": [],
                    "binding_fingerprint": "b" * 64,
                }
            )
        )
        return huron.deployment_route(file)

    file.write_text(json.dumps(project()))
    opts = {
        "POLARIS_REALM": "datalake",
        "CATALOG": "earth-observations",
        "NAMESPACE": "products",
        "CONSTELLATION_INSIGHTS_WORKLOAD": "reader",
    }
    for prop in [
        {"CONSTELLATION_INSIGHTS_CATALOG": str(file)},
        {"CONSTELLATION_INSIGHTS_DISCOVERY_MAP": json.dumps(layout.repositories())},
    ]:
        env = opts | prop
        monkeypatch.setattr(polaris, "_settings", lambda env=env: env)
        calls = []
        monkeypatch.setattr(
            polaris, "_request", lambda _, path, calls=calls, **kw: calls.append(path)
        )
        assert polaris.repository("source_noaa_glm") is None
        assert (
            "/earth-observations/namespaces/noaa%1Fgoes-r/icechunk-repositories/"
            in calls[0]
        )
        assert (
            quote(huron.resolve(env, "source_nasa_cmr")[0]["NAMESPACE"]) == "nasa%1Fcmr"
        )
        with pytest.raises(PermissionError):
            polaris.repository("atlas", write=True)
    route["repository_namespaces"]["constellation_atlas"] = ["noaa"]
    with pytest.raises(ValueError, match="atlas namespace"):
        project()
    del route["repository_namespaces"]["constellation_source_noaa_glm"]
    with pytest.raises(ValueError, match="every repository"):
        project()
