"""Reconcile reviewed Icechunk metadata using the signed-in Huron CLI session."""

import argparse
import json
import os
import re
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote
from uuid import UUID

API = "/api/v1"
SCHEMA = "constellation-insights-dataset"
PROFILE = {
    "type": "object",
    "additionalProperties": False,
    "required": ["title", "group", "category", "description", "keywords"],
    "properties": {
        **{
            name: {"type": "string"}
            for name in (
                "title",
                "group",
                "description",
                "field",
                "version",
                "code_hash",
                "parameters",
            )
        },
        "category": {
            "type": "string",
            "enum": ["measurements", "events", "models", "context"],
        },
        "keywords": {"type": "array", "items": {"type": "string"}},
    },
}
CONCEPTS = {name: f"constellation-insights:{name}" for name in PROFILE["properties"]}
DEFAULTS = {
    "organization": "constellation-insights",
    "catalog": "constellation-insights",
    "namespace": "observations",
    "deployment": "lakehouse",
    "endpoint": "http://127.0.0.1:8181",
    "client_secret_env": "HURON_POLARIS_READER_CONSTELLATION",
}


def _segment(value):
    return value not in {"huron", "metadata"} and re.fullmatch(
        "[a-z0-9][a-z0-9_-]{0,62}", value
    )


def _check_role(role):
    if not re.fullmatch("[a-zA-Z0-9._-]{1,128}", role) or role.upper() in {
        "ALL",
        ".",
        "..",
    }:
        raise ValueError("Use a dedicated principal and catalog role")


def _namespaces(target):
    """Build the exact approval tree used by bindings, grants and the reader."""
    approved = target["approved_repositories"]
    if "repository_namespaces" not in target:
        if "namespace_identities" in target or "detail_roles" in target:
            raise ValueError("Supply the repository namespace map")
        return {
            target.get("namespace", DEFAULTS["namespace"]): {
                "namespace": [target["native_namespace"]],
                "identity": target.get("namespace_identity"),
                "icechunk": sorted(approved),
            }
        }
    identities = target["namespace_identities"]
    roles = target["detail_roles"]
    paths = target["repository_namespaces"]
    # The site installer generates grants directly before a live inventory is
    # available. Never grant its discovery client reads on operational tables.
    atlas = [name for name in approved if name.endswith("_atlas")]
    if len(atlas) != 1 or paths.get(atlas[0]) != [target["native_namespace"]]:
        raise ValueError("Review the primary Atlas namespace")
    prefix = atlas[0].removesuffix("_atlas")
    if (
        not re.fullmatch("[a-z][a-z0-9_]*", prefix)
        or paths.keys() != set(approved) | {f"{prefix}_state", f"{prefix}_runs"}
        or any(
            not re.fullmatch(f"{prefix}_(atlas|source_[a-z][a-z0-9_]*)", name)
            for name in approved
        )
    ):
        raise ValueError(
            "Review repository namespaces and exclude operations from discovery"
        )
    if not 1 <= len(identities) <= 32 or len(set(identities.values())) != len(
        identities
    ):
        raise ValueError("Approve at most 32 namespaces with distinct identities")
    if roles.keys() != {p for p in identities if "." in p} or len(
        {target["role"], *roles.values()}
    ) != 1 + len(roles):
        raise ValueError("Use a distinct detail role for every nested namespace")
    for role in roles.values():
        _check_role(role)
    if (
        target["namespace"] != target["native_namespace"]
        or target["namespace"] not in identities
        or target.get("namespace_identity", identities[target["namespace"]])
        != identities[target["namespace"]]
    ):
        raise ValueError("Check the primary namespace and identity")
    tree = {}
    for path in sorted(identities, key=lambda p: (p.count("."), p)):
        parts = path.split(".")
        if (
            len(parts) > 16
            or len(target["catalog"]) + 1 + len(path) > 255
            or not all(map(_segment, parts))
            or ("." in path and path.rpartition(".")[0] not in tree)
        ):
            raise ValueError(f"Invalid or missing parent for namespace {path}")
        tree[path] = {
            "namespace": parts,
            "identity": identities[path],
            "icechunk": [],
        }
        if path in roles:
            tree[path]["detail_role"] = roles[path]
    for name, parts in sorted(paths.items()):
        if not isinstance(parts, list) or not all(isinstance(p, str) for p in parts):
            raise ValueError(f"Use namespace components for {name}")
        node = tree.get(".".join(parts))
        if not node or parts != node["namespace"]:
            raise ValueError(f"Unapproved namespace for {name}")
        if name in approved:
            node["icechunk"].append(name)
    return tree


def review(inventory, target):
    """Check both sides before using any login or modifying metadata."""
    if inventory["origin"] != "polaris" or not inventory["publication"]["live"]:
        raise ValueError("Only a live Polaris inventory can be approved")
    for key in ("realm", "native_catalog", "native_namespace"):
        if inventory[key] != target[key]:
            raise ValueError(f"Wrong deployment for {key}")
    approved = target["approved_repositories"]
    prefix = inventory["prefix"]
    populated = {row["reference"] for row in inventory["assets"].values()}
    empty = inventory["empty_repositories"]
    names = populated.union(empty)
    if (
        sorted(approved) != inventory["repositories"]
        or sorted(names) != sorted(approved)
        or sorted(names - populated) != empty
        or sorted(names) != sorted(inventory["snapshots"])
        or f"{prefix}_atlas" not in populated
        or not re.fullmatch("[a-z][a-z0-9_]*", prefix)
        or any(
            not re.fullmatch(f"{prefix}_(atlas|source_[a-z][a-z0-9_]*)", name)
            or not inventory["snapshots"].get(name)
            for name in names
        )
    ):
        raise ValueError("Review the exact published repositories and snapshot IDs")
    for key, asset in inventory["assets"].items():
        if (
            asset["kind"] != "icechunk"
            or key != f"{asset['reference']}/{asset['metadata']['group']}"
        ):
            raise ValueError("Invalid asset identity")
    if "repository_namespaces" in inventory and (
        inventory["repository_namespaces"] != target.get("repository_namespaces")
    ):
        raise ValueError("Inventory repository namespaces differ from target")
    tree = _namespaces(target)
    for path, assets in inventory.get("satellite_assets", {}).items():
        if path not in tree or path.count(".") < 2:
            raise ValueError(f"Unapproved satellite namespace {path}")
        for key, asset in assets.items():
            if (
                key not in inventory["assets"]
                or asset["kind"] != "icechunk"
                or key != f"{asset['reference']}/{asset['metadata']['group']}"
                or asset["reference"] in tree[path]["icechunk"]
            ):
                raise ValueError(f"Invalid satellite asset {path}/{key}")
    edges = set()
    for edge in inventory["relationships"]:
        key = (edge["source"], edge["relation"], edge["target"])
        if (
            key in edges
            or edge["source"] == edge["target"]
            or edge["relation"] not in {"related", "derived_from"}
            or not {edge["source"], edge["target"]} <= inventory["assets"].keys()
        ):
            raise ValueError("Invalid lineage")
        edges.add(key)


def grants(target):
    """Generate only the missing-role setup and metadata grants for operator review."""
    role = target["role"]
    _check_role(role)
    tree = _namespaces(target)
    catalog = quote(target["native_catalog"], safe="")
    management = "/api/management/v1"
    roles = f"{management}/catalogs/{catalog}/catalog-roles"
    assignments = f"{management}/principal-roles/{role}/catalog-roles/{catalog}"
    catalog_role = {"catalogRole": {"name": role}}
    permissions = [
        {"type": "catalog", "privilege": "NAMESPACE_LIST"},
        *(
            {
                "type": "namespace",
                "namespace": node["namespace"],
                "privilege": privilege,
            }
            for node in tree.values()
            for privilege in ("NAMESPACE_READ_PROPERTIES", "TABLE_LIST")
        ),
        *(
            {
                "type": "table",
                "namespace": node["namespace"],
                "tableName": name,
                "privilege": "TABLE_READ_PROPERTIES",
            }
            for node in tree.values()
            for name in node["icechunk"]
        ),
    ]
    return [
        {"method": "POST", "path": roles, "body": catalog_role},
        {"method": "PUT", "path": assignments, "body": catalog_role},
        *(
            {
                "method": "PUT",
                "path": f"{roles}/{role}/grants",
                "body": {"grant": permission},
            }
            for permission in permissions
        ),
    ]


def native(target, node=None):
    return {
        "deployment": target["deployment"],
        "realm": target["realm"],
        "catalog": target["native_catalog"],
        "namespace": node["namespace"] if node else [],
        "identity": node["identity"] if node else target["catalog_identity"],
    }


def reader(target, bindings):
    settings = native(target)
    settings.pop("namespace")
    return {
        **settings,
        **{
            k: target[k] for k in ("endpoint", "role", "client_id", "client_secret_env")
        },
        "catalog_id": bindings[target["namespace"]]["catalog_id"],
        "namespaces": [
            {"namespace_id": bindings[path]["namespace_id"], **node}
            for path, node in _namespaces(target).items()
        ],
    }


def _bind(api, create, target, org, cat, tree, changes, apply, verify):
    """Visit parents first. Reject replacement, including changed local IDs."""
    owner = api.get(org)
    expected = dict(target.get("bindings", {}))
    if "bindings" in target and expected.keys() != tree.keys():
        raise ValueError("Expected bindings must cover the entire namespace tree")
    if target.get("binding"):
        path = target["namespace"]
        if expected.setdefault(path, target["binding"]) != target["binding"]:
            raise ValueError("Conflicting expected binding for primary namespace")
    if any(b["organization_id"] != owner["id"] for b in expected.values()):
        raise ValueError("Organization changed")

    def link(path, row, node=None, parent=None, pinned=False):
        desired = native(target, node)
        if row is not None:
            if row["storage"] or row["organization"] != owner["name"]:
                raise ValueError(f"Ownership or storage conflict on {path}")
            response = api.request("GET", f"{path}/binding")
            current = response.json()
            key = "namespace_id" if node else "catalog_id"
            if current[key] != row["id"] or (
                node
                and (
                    current["catalog_id"] != catalog["id"]
                    or current["parent_revision"]
                    != (parent["revision"] if parent else 0)
                )
            ):
                raise ValueError(f"Parent or local identity changed on {path}")
            if current["target"] == desired:
                return current
            if current["target"] or current["revision"] or pinned:
                raise ValueError(f"Refusing to replace a binding on {path}")
        changes.append(f"link {path}")
        if apply:
            return api.put(
                f"{path}/binding",
                json=desired,
                headers={"If-Match": response.headers["etag"]},
            )

    catalog = next(
        (r for r in api.pages(f"{API}/catalogs") if r["name"] == target["catalog"]),
        None,
    )
    if not catalog:
        if expected:
            raise ValueError("Expected catalog is missing")
        catalog = create(
            f"{org}/catalogs",
            {
                "name": target["catalog"],
                "backend": "polaris",
                "display_name": "Constellation Insights",
            },
            "catalog",
        )
    if catalog:
        hierarchy = api.get(f"{cat}/hierarchy")
        if hierarchy["provision_enabled"] or verify and not hierarchy["native_enabled"]:
            raise ValueError("Verify discovery with provisioning disabled")
    root = link(cat, catalog, pinned=bool(expected))
    known = {"": catalog}
    children = {}
    bindings = {}
    for path, node in tree.items():
        parent, _, name = path.rpartition(".")
        if parent not in children:
            children[parent] = {}
            if known[parent]:
                children[parent] = {
                    row["path"]: row
                    for row in api.pages(f"{cat}/namespaces", {"parent": parent})
                }
        row = children[parent].get(path)
        if not row:
            if path in expected:
                raise ValueError(f"Expected namespace {path} is missing")
            row = create(
                f"{cat}/namespaces",
                {"name": name, "parent": parent, "backend": "polaris"},
                f"namespace {path}",
            )
        known[path] = row
        binding = link(
            f"{cat}/namespaces/{path}",
            row,
            node,
            bindings[parent] if parent else root,
            path in expected,
        )
        if binding:
            binding = {**binding, "organization_id": owner["id"]}
        if path in expected and expected[path] != binding:
            raise ValueError(f"Binding identity or revision changed on {path}")
        bindings[path] = binding
    return bindings


def _mapping(api, create, org):
    profile = next(
        api.pages(f"{org}/schemas", {"name": SCHEMA, "latest": "true"}), None
    )
    if not profile:
        profile = create(
            f"{org}/schemas",
            {"name": SCHEMA, "document": PROFILE, "expected_version": 0},
            "schema",
        )
    if profile and (
        profile["document"] != PROFILE
        or profile["extends_id"]
        or profile["version"] != 1
    ):
        raise ValueError("Schema differs from the reviewed profile")
    path = f"{API}/schemas/{profile['id']}/mappings" if profile else None
    mapping = next(api.pages(path), None) if profile else None
    if not mapping:
        mapping = create(path, {"fields": CONCEPTS, "expected_version": 0}, "mapping")
    if mapping and (mapping["fields"] != CONCEPTS or mapping["version"] != 1):
        raise ValueError("Concept mapping differs from the reviewed fields")
    return mapping


def _assets(api, create, assets, ns, binding, mapping):
    existing = {}
    if binding:
        for row in api.pages(f"{ns}/assets"):
            key = f"{row['reference']}/{row['metadata'].get('group')}"
            if row["kind"] != "icechunk" or key not in assets:
                continue
            if key in existing:
                raise ValueError(f"Duplicate descriptions for {key}")
            existing[key] = row
    ids = {}
    for key, asset in assets.items():
        body = {
            **asset,
            "namespace_id": binding and binding["namespace_id"],
            "revision": binding and binding["revision"],
            "mapping_id": mapping and mapping["id"],
        }
        row = existing.get(key)
        if row and any(row[k] != v for k, v in body.items()):
            raise ValueError(f"Description changed for {key}")
        if not row:
            row = create(f"{ns}/assets", body, f"asset {ns.rsplit('/', 1)[1]}/{key}")
        if row:
            ids[key] = row["id"]
    return ids, existing


def _relationships(api, create, relationships, ids, existing):
    edges = defaultdict(list)
    for edge in relationships:
        edges[edge["source"]].append(edge)
    for source, items in edges.items():
        old = {}
        if source in existing:
            for item in api.pages(f"{API}/assets/{ids[source]}/relationships"):
                if item["source_id"] == ids[source]:
                    old[item["target_id"], item["relation"]] = item["evidence"]
        for edge in items:
            destination = ids.get(edge["target"])
            relation = edge["relation"]
            if (destination, relation) in old:
                if old[destination, relation] != edge["evidence"]:
                    raise ValueError(f"Lineage evidence changed for {source}")
                continue
            create(
                f"{API}/relationships",
                {
                    "source_id": ids.get(source),
                    "target_id": destination,
                    "relation": relation,
                    "evidence": edge["evidence"],
                },
                f"{source} {relation} {edge['target']}",
            )


def _descriptions(api, create, inventory, cat, tree, bindings, mapping):
    """Keep selectors separate from the canonical IDs used by lineage."""
    owners = {name: path for path, node in tree.items() for name in node["icechunk"]}
    by_path = defaultdict(dict)
    for key, asset in inventory["assets"].items():
        by_path[owners[asset["reference"]]][key] = asset
    ids, existing, selectors = {}, set(), {}
    relationships = list(inventory["relationships"])
    for path in tree:
        shared = inventory.get("satellite_assets", {}).get(path, {})
        assets = by_path[path] | shared
        if not assets:
            continue
        found, old = _assets(
            api, create, assets, f"{cat}/namespaces/{path}", bindings[path], mapping
        )
        if shared:
            selectors[path] = {k: v for k, v in found.items() if k in shared}
        for key, asset in assets.items():
            # Only selectors need a path prefix. The original key always
            # resolves to the canonical group, even during a dry run.
            source = key
            if key in shared:
                source = f"{path}/{key}"
                owner = owners[asset["reference"]]
                relationships.append(
                    {
                        "source": source,
                        "target": key,
                        "relation": "related",
                        "evidence": f"Spacecraft selection from the shared Icechunk group in {owner}.",
                    }
                )
            if key in found:
                ids[source] = found[key]
            if key in old:
                existing.add(source)
    _relationships(api, create, relationships, ids, existing)
    canonical = {key: ids[key] for key in inventory["assets"] if key in ids}
    return canonical, selectors


def _verify_native(api, tree, cat):
    for path, node in tree.items():
        params = {"path": path, "kind": "icechunk"}
        names = sorted(r["name"] for r in api.pages(f"{cat}/native", params))
        if names != node["icechunk"]:
            raise ValueError(
                f"Native listing differs from approved repositories at {path}"
            )
        for name in names:
            details = api.get(f"{cat}/native/detail", params={**params, "name": name})
            if details["name"] != name:
                raise ValueError(f"Unexpected native detail for {path}/{name}")


def _fingerprints(api, cat, bindings):
    fingerprints = {}
    for path, binding in bindings.items():
        if not binding:
            continue
        response = api.request("GET", f"{cat}/namespaces/{path}/binding")
        if response.json() != {
            k: v for k, v in binding.items() if k != "organization_id"
        }:
            raise ValueError(f"Binding changed during reconciliation on {path}")
        tag = response.headers["etag"]
        if not re.fullmatch('"[0-9a-f]{64}"', tag):
            raise ValueError("Missing a strong binding ETag")
        fingerprints[path] = tag[1:-1]
    return fingerprints


def reconcile(api, inventory, target, *, apply=False, verify=False):
    """Single operator, additive writes only. Huron does not deduplicate descriptions."""
    target = DEFAULTS | target
    review(inventory, target)
    operations = grants(target)
    tree = _namespaces(target)
    for key in ("organization", "catalog", "namespace"):
        if not _segment(target[key]):
            raise ValueError(f"Invalid local {key}")
    org = f"{API}/organizations/{target['organization']}"
    cat = f"{API}/catalogs/{target['catalog']}"
    instance = api.get("/healthz", auth=False)["instance_id"]
    if target.get("instance_id", instance) != instance:
        raise ValueError("Huron instance changed")
    if "polaris" not in api.get(f"{API}/capabilities")["modules"]:
        raise ValueError("Huron has Polaris disabled")
    changes = []

    def create(path, body, label):
        changes.append(label)
        return api.post(path, json=body) if apply else None

    bindings = _bind(api, create, target, org, cat, tree, changes, apply, verify)
    mapping = _mapping(api, create, org)
    ids, selectors = _descriptions(api, create, inventory, cat, tree, bindings, mapping)
    if verify:
        if changes:
            raise ValueError("Pending changes. Run the read-only review first")
        _verify_native(api, tree, cat)
    route = None
    fingerprints = _fingerprints(api, cat, bindings)
    binding = bindings[target["namespace"]]
    fingerprint = fingerprints.get(target["namespace"])
    if all(bindings.values()):
        prefix = inventory["prefix"]
        route = {
            "instance_id": instance,
            "organization": target["organization"],
            "local_catalog": target["catalog"],
            "local_namespace": target["namespace"],
            "deployment": target["deployment"],
            "realm": target["realm"],
            "catalog": target["native_catalog"],
            "namespace": target["native_namespace"],
            "prefix": prefix,
            "repositories": inventory["repositories"],
            "empty_repositories": inventory["empty_repositories"],
            "operational_repositories": [f"{prefix}_runs", f"{prefix}_state"],
            "binding_fingerprint": fingerprint,
            "binding": binding,
        }
        if "repository_namespaces" in target:
            route["repository_namespaces"] = target["repository_namespaces"]
    return {
        "changes": changes,
        "binding": binding,
        "bindings": bindings,
        "binding_fingerprint": fingerprint,
        "binding_fingerprints": fingerprints,
        "route": route,
        "polaris_readers": [reader(target, bindings)] if route else [],
        "grants": operations,
        "assets": ids,
        "satellite_assets": selectors,
        "verified": verify,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("target", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--verify", action="store_true")
    mode.add_argument(
        "--grants", action="store_true", help="Print a plan without Huron sign-in"
    )
    args = parser.parse_args()
    inventory = json.loads(args.inventory.read_text())
    target = DEFAULTS | json.loads(args.target.read_text())
    review(inventory, target)
    if args.grants:
        print(json.dumps(grants(target), indent=2))
        return

    import httpx
    from huron.applications.api.readers import ReaderSettings
    from huron.applications.cli.client import ApiClient
    from huron.applications.cli.config import Config, config_path
    from huron.applications.cli.errors import CliError
    from huron.applications.cli.login import Oidc, Session
    from huron.applications.cli.state import StateDir, state_root
    from huron.pkg.clock import SystemClock

    # Validate reader syntax before creating resources that supply the real IDs.
    placeholders = {
        path: {"catalog_id": str(UUID(int=0)), "namespace_id": str(UUID(int=i))}
        for i, path in enumerate(_namespaces(target), start=1)
    }
    ReaderSettings.model_validate(reader(target, placeholders))
    config = Config.load(config_path(os.environ), os.environ)
    if not os.getenv("HURON_API_URL") or not os.getenv("HURON_ISSUER"):
        raise ValueError(
            "Set HURON_API_URL and HURON_ISSUER for the signed-in installation"
        )
    try:
        with httpx.Client(timeout=30, follow_redirects=False) as http:
            session = Session(
                ApiClient(http, config.api_url),
                lambda: Oidc(http, config.issuer, config.client_id),
                StateDir(state_root(os.environ)),
                SystemClock(),
            )
            api = ApiClient(http, config.api_url, session.token)
            report = reconcile(api, inventory, target, verify=args.verify)
            if args.apply:
                report = reconcile(api, inventory, target, apply=True)
    except CliError as exc:
        raise SystemExit(
            f"Huron request failed ({exc.code or exc.exit_code.name})"
        ) from None
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
