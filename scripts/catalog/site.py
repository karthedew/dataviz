"""Adopt this workstation's existing Icechunk histories into the datalake realm.

Hold the old writers throughout migration. Never change a source object,
adopt someone else's catalog or rotate an existing principal.
"""

import argparse
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import uuid4

from scripts.catalog import huron, layout

MGMT = "/api/management/v1"
CAT = f"{MGMT}/catalogs/{layout.CATALOG}"
ROLES = f"{CAT}/catalog-roles"
NAMESPACES = f"/api/catalog/v1/{layout.CATALOG}/namespaces"
LAKE = Path.home() / "repo/lakehouse/k8s"
PRIVATE = layout.ROOT / ".local/catalog"
POLARIS = "http://127.0.0.1:8181"
S3 = "http://127.0.0.1:9100"
MARKER = "constellation-insights.identity"


def save(path, value):
    """Persist state atomically, including credentials issued only once."""
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as temp:
        temp.write(value if isinstance(value, str) else json.dumps(value, indent=2))
        temp.flush()
        os.fsync(temp.fileno())
    Path(temp.name).replace(path)


def load(path):
    return json.loads(path.read_bytes())


def settings(path):
    return dict(
        line.split("=", 1)
        for line in path.read_text().splitlines()
        if line and not line.startswith("#") and "=" in line
    )


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Polaris:
    def __init__(self, realm, client, secret):
        self.realm = realm
        self.auth = urlencode(
            {
                "grant_type": "client_credentials",
                "client_id": client,
                "client_secret": secret,
                "scope": "PRINCIPAL_ROLE:ALL",
            }
        ).encode()
        self.opener = build_opener(ProxyHandler({}), _NoRedirect())
        self.token = None

    def _send(self, method, path, data, login=False):
        headers = {"Polaris-Realm": self.realm, "Accept": "application/json"}
        if login:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            headers.update(
                {
                    "Authorization": f"Bearer {self.token}",
                    "Content-Type": "application/json",
                }
            )
        request = Request(POLARIS + path, data, headers, method=method)
        with self.opener.open(request, timeout=60) as response:
            return json.loads(response.read() or b"{}")

    def request(self, method, path, body=None, missing=()):
        for attempt in range(2):
            if not self.token:
                self.token = self._send(
                    "POST", "/api/catalog/v1/oauth/tokens", self.auth, login=True
                )["access_token"]
            try:
                return self._send(
                    method,
                    path,
                    json.dumps(body).encode() if body is not None else None,
                )
            except HTTPError as exc:
                if exc.code == 401 and not attempt:
                    self.token = None
                    continue
                if exc.code in missing:
                    return None
                raise RuntimeError(
                    f"Polaris {self.realm} {method} {path} returned HTTP {exc.code}"
                ) from None


def endpoint(catalog, parts):
    return f"/api/catalog/polaris/v1/{catalog}/namespaces/{'%1F'.join(parts)}/icechunk-repositories"


def source_manifest(source):
    rows = []
    for name in sorted(layout.repositories()):
        path = f"{endpoint('lakehouse', ['demo'])}/{name}"
        repo = source.request("GET", path)["repository"]
        if (
            repo["name"] != name
            or repo["location"].rstrip("/") != f"s3://lakehouse/demo/{name}"
        ):
            raise ValueError(f"Unexpected source registration for {name}")
        rows.append({"name": name, "location": repo["location"]})
    return {"registrations": rows}


def plan(instance):
    """Stable deployment identities are assigned at creation and checked on every retry."""
    marker = uuid4().hex
    return {
        **huron.DEFAULTS,
        "instance_id": instance,
        "realm": layout.REALM,
        "organization": layout.ORGANIZATION,
        "catalog": layout.CATALOG,
        "native_catalog": layout.CATALOG,
        "namespace": "products",
        "native_namespace": "products",
        "catalog_identity": marker,
        "namespace_identities": {p: uuid4().hex for p in layout.namespaces()},
        "role": f"ci-metadata-{marker[:12]}",
        "detail_roles": {
            p: f"ci-check-{marker[:12]}-{i}"
            for i, p in enumerate(layout.namespaces())
            if "." in p
        },
        "repository_namespaces": layout.repositories(),
        "approved_repositories": sorted(
            layout.repositories().keys() - set(layout.OPERATIONS)
        ),
    }


def catalog_body(target, region):
    return {
        "name": layout.CATALOG,
        "type": "INTERNAL",
        "properties": {
            MARKER: target["catalog_identity"],
            "default-base-location": layout.BASE,
            "polaris.config.allow.client-specified.table.location": "true",
            "polaris.config.enable.credential.vending": "true",
        },
        "storageConfigInfo": {
            "storageType": "S3",
            "allowedLocations": [layout.BASE],
            "endpoint": S3,
            "endpointInternal": "http://rustfs:9000",
            "stsEndpoint": "http://rustfs:9000",
            "region": region,
            "pathStyleAccess": True,
            "kmsUnavailable": True,
            "stsUnavailable": False,
        },
    }


def provision(api, target, region):
    """Create only new, scoped catalog objects. Never repoint a name."""
    body = catalog_body(target, region)
    found = api.request("GET", CAT, missing=(404,))
    if found is None:
        api.request("POST", f"{MGMT}/catalogs", {"catalog": body})
        found = api.request("GET", CAT)
    props = found["properties"]
    storage = found["storageConfigInfo"]
    if (
        props.get(MARKER) != target["catalog_identity"]
        or props["default-base-location"].rstrip("/") != layout.BASE.rstrip("/")
        or any(
            props.get(k) != v
            for k, v in body["properties"].items()
            if k.startswith("polaris.config.")
        )
        or any(
            storage.get(k) != body["storageConfigInfo"][k]
            for k in (
                "storageType",
                "region",
                "pathStyleAccess",
                "endpoint",
                "endpointInternal",
                "stsEndpoint",
            )
        )
        or [s.rstrip("/") for s in storage["allowedLocations"]]
        != [layout.BASE.rstrip("/")]
    ):
        raise ValueError(
            "Refusing to adopt an existing catalog with a different identity or storage"
        )
    api.request(
        "PUT",
        f"{ROLES}/catalog_admin/grants",
        {"grant": {"type": "catalog", "privilege": "CATALOG_MANAGE_CONTENT"}},
    )
    api.request(
        "PUT",
        f"{MGMT}/principal-roles/service_admin/catalog-roles/{layout.CATALOG}",
        {"catalogRole": {"name": "catalog_admin"}},
    )
    for path in layout.namespaces():
        parts = path.split(".")
        url = f"{NAMESPACES}/{'%1F'.join(parts)}"
        location = layout.BASE + "/".join(parts)
        identity = target["namespace_identities"][path]
        row = api.request("GET", url, missing=(404,))
        if row is None:
            api.request(
                "POST",
                NAMESPACES,
                {
                    "namespace": parts,
                    "properties": {"location": location, MARKER: identity},
                },
            )
            row = api.request("GET", url)
        if (
            row["namespace"] != parts
            or row["properties"].get(MARKER) != identity
            or row["properties"]["location"].rstrip("/") != location
        ):
            raise ValueError(
                f"Different Polaris namespace identity or location at {path}"
            )


def register(api, target, destination):
    for row in destination["registrations"]:
        name = row["name"]
        path = endpoint(layout.CATALOG, target["repository_namespaces"][name])
        detail = f"{path}/{name}"
        current = api.request("GET", detail, missing=(404,))
        if current is None:
            api.request("POST", path, row)
            current = api.request("GET", detail)
        repo = current["repository"]
        if repo["name"] != name or repo["location"] != row["location"]:
            raise ValueError(f"Registration conflict for {name}")


def principal(api, name):
    file = PRIVATE / f"{name}.json"
    path = f"{MGMT}/principals"
    if not file.exists():
        # A duplicate name is a hard error. Recovery never resets a secret.
        result = api.request(
            "POST",
            path,
            {"principal": {"name": name}, "credentialRotationRequired": False},
        )
        save(file, result["credentials"])
    credentials = load(file)
    if api.request("GET", f"{path}/{name}")["clientId"] != credentials["clientId"]:
        raise ValueError(f"Restore credentials for {name}")
    return credentials


def _only_members(api, path, allowed, field="roles"):
    members = {item["name"] for item in api.request("GET", path)[field]}
    if not members.issubset(allowed):
        raise ValueError(f"Unexpected Polaris assignment at {path}")


def assign(api, principal_name, role, grants):
    principal_role = {"principalRole": {"name": role}}
    catalog_role = {"catalogRole": {"name": role}}
    api.request("POST", f"{MGMT}/principal-roles", principal_role, missing=(409,))
    api.request("POST", ROLES, catalog_role, missing=(409,))
    path = f"{ROLES}/{role}/grants"
    existing = api.request("GET", path)["grants"]
    if any(g not in grants for g in existing):
        raise ValueError(f"Unexpected Polaris grants on {role}")
    _only_members(
        api, f"{MGMT}/principal-roles/{role}/principals", {principal_name}, "principals"
    )
    _only_members(api, f"{ROLES}/{role}/principal-roles", {role})
    _only_members(
        api, f"{MGMT}/principal-roles/{role}/catalog-roles/{layout.CATALOG}", {role}
    )
    for grant in grants:
        if grant not in existing:
            api.request("PUT", path, {"grant": grant})
    api.request(
        "PUT",
        f"{MGMT}/principal-roles/{role}/catalog-roles/{layout.CATALOG}",
        catalog_role,
    )
    api.request(
        "PUT", f"{MGMT}/principals/{principal_name}/principal-roles", principal_role
    )


def data_grants(target, writer):
    grants = [{"type": "catalog", "privilege": "CATALOG_READ_CONFIG"}]
    for name, parts in target["repository_namespaces"].items():
        if not writer and name in layout.OPERATIONS:
            continue
        for privilege in (
            "TABLE_READ_PROPERTIES",
            "TABLE_READ_DATA",
            "TABLE_WRITE_DATA",
        )[: 3 if writer else 2]:
            grants.append(
                {
                    "type": "table",
                    "tableName": name,
                    "namespace": parts,
                    "privilege": privilege,
                }
            )
    return grants


def write_env(name, values):
    if not all(
        isinstance(v, str) and re.fullmatch(r"[a-zA-Z0-9._:/+=@-]+", v)
        for v in values.values()
    ):
        raise ValueError("Unexpected format in Polaris client settings")
    save(PRIVATE / name, "".join(f"{k}={v}\n" for k, v in values.items()))


def clients(api, target, region):
    for job, host, storage in (
        ("reader", "lakehouse-control-plane:30181", "lakehouse-control-plane:30900"),
        (
            "writer",
            "polaris.lakehouse.svc.cluster.local:8181",
            "rustfs.lakehouse.svc.cluster.local:9000",
        ),
    ):
        name = f"ci-{job}-{target['catalog_identity'][:12]}"
        auth = principal(api, name)
        _only_members(api, f"{MGMT}/principals/{name}/principal-roles", {name})
        assign(api, name, name, data_grants(target, job == "writer"))
        write_env(
            f"{job}.env",
            {
                "POLARIS_REALM": layout.REALM,
                "CATALOG": layout.CATALOG,
                "NAMESPACE": "products",
                "POLARIS_URL": "http://" + host,
                "S3_ENDPOINT": "http://" + storage,
                "S3_BUCKET": layout.BUCKET,
                "S3_REGION": region,
                "POLARIS_CLIENT_ID": auth["clientId"],
                "POLARIS_CLIENT_SECRET": auth["clientSecret"],
            },
        )
    name = target["role"]
    auth = principal(api, name)
    _only_members(
        api,
        f"{MGMT}/principals/{name}/principal-roles",
        {name, *target["detail_roles"].values()},
    )
    target["client_id"] = auth["clientId"]
    main = [
        operation["body"]["grant"]
        for operation in huron.grants(target)
        if "grant" in operation["body"]
    ]
    assign(api, name, name, main)
    for path, detail in target["detail_roles"].items():
        assign(
            api,
            name,
            detail,
            [
                {
                    "type": "namespace",
                    "namespace": path.split("."),
                    "privilege": "NAMESPACE_READ_PROPERTIES",
                }
            ],
        )
    write_env("metadata.env", {target["client_secret_env"]: auth["clientSecret"]})
    save(PRIVATE / "target.json", target)


def migrate(env, instance, source, destination, s3):
    from scripts.catalog.copy_repositories import copy_repositories

    state = PRIVATE / "ownership.json"
    if not state.exists():
        if (PRIVATE / "target.json").exists():
            raise ValueError(
                "Existing target requires manual review before a new enrollment"
            )
        if layout.BUCKET in {b["Name"] for b in s3.list_buckets()["Buckets"]}:
            if s3.list_objects_v2(
                Bucket=layout.BUCKET, Prefix=f"{layout.CATALOG}/", MaxKeys=1
            ).get("Contents"):
                raise ValueError(
                    "Destination prefix already contains data without a migration record"
                )
        else:
            s3.create_bucket(Bucket=layout.BUCKET)
        save(state, plan(instance))
    target = load(state)
    if (
        instance != target["instance_id"]
        or target["realm"] != layout.REALM
        or target["catalog"] != layout.CATALOG
        or target["repository_namespaces"] != layout.repositories()
        or set(target["namespace_identities"]) != set(layout.namespaces())
    ):
        raise ValueError("Restore the matching migration plan before resuming")
    admin = Polaris(
        layout.REALM, env["POLARIS_ROOT_CLIENT_ID"], env["POLARIS_ROOT_CLIENT_SECRET"]
    )
    provision(admin, target, env["S3_REGION"])
    print(
        "Copying and verifying all 19 Icechunk histories. Existing objects must match.",
        flush=True,
    )
    result = copy_repositories(source, destination, s3, writers_paused=True)
    save(PRIVATE / "copy.json", result)
    register(admin, target, destination)
    clients(admin, target, env["S3_REGION"])
    print("Verified", result["objects"], "objects and", result["bytes"], "bytes")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["inspect", "migrate"])
    parser.add_argument("--writers-paused", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    if args.action == "migrate" and not args.writers_paused:
        parser.error("Pause all writers before copying")
    import boto3
    from botocore.config import Config

    env = settings(LAKE / ".env")
    reader = settings(LAKE / ".env.reader")
    if any(
        reader.get(k) != v
        for k, v in {
            "POLARIS_REALM": "Raw",
            "CATALOG": "lakehouse",
            "NAMESPACE": "demo",
            "S3_BUCKET": "lakehouse",
        }.items()
    ):
        raise ValueError("The source installation differs from Raw/lakehouse/demo")
    source = source_manifest(
        Polaris("Raw", reader["POLARIS_CLIENT_ID"], reader["POLARIS_CLIENT_SECRET"])
    )
    destination = layout.destination()
    s3 = boto3.client(
        "s3",
        endpoint_url=S3,
        region_name=env["S3_REGION"],
        aws_access_key_id=env["RUSTFS_ACCESS_KEY"],
        aws_secret_access_key=env["RUSTFS_SECRET_KEY"],
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )
    if args.action == "inspect":
        save(PRIVATE / "source.json", source)
        save(PRIVATE / "destination.json", destination)
        print(
            "Verified 19 source registrations. Target datalake / earth-observations",
            layout.BASE,
        )
        for path in layout.namespaces():
            print(" ", path)
        return
    if source != load(PRIVATE / "source.json") or destination != load(
        PRIVATE / "destination.json"
    ):
        raise ValueError("Registration addresses changed after preflight")
    instance = load(PRIVATE / "installation.json")["instance_id"]
    migrate(env, instance, source, destination, s3)


if __name__ == "__main__":
    main()
