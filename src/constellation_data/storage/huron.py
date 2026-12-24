"""Resolve reviewed catalog routes and request Keycloak workload tokens."""

import json
import re
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def secure_endpoint(url):
    """Keep workload evidence on the configured transport."""
    parts = urlsplit(url)
    if (
        not parts.hostname
        or parts.username is not None
        or parts.query
        or parts.fragment
        or not (
            parts.scheme == "https"
            or (
                parts.scheme == "http"
                and parts.hostname in ("localhost", "127.0.0.1", "::1")
            )
        )
    ):
        raise ValueError("Use an HTTPS service endpoint or HTTP on loopback")
    return url


def request_json(request):
    with build_opener(_NoRedirects()).open(request, timeout=30) as response:
        return json.load(response)


def token(env):
    """Acquire fresh group evidence for each lease, never persisted in the store."""
    form = urlencode(
        {
            "grant_type": "client_credentials",
            "client_id": env["HURON_CLIENT_ID"],
            "client_secret": env["HURON_CLIENT_SECRET"],
        }
    ).encode()
    return request_json(Request(secure_endpoint(env["HURON_TOKEN_URL"]), data=form))[
        "access_token"
    ]


def _namespace(mapping, repository):
    """Encode native levels with the Iceberg REST delimiter before URL quoting."""
    path = mapping.get(repository) if isinstance(mapping, dict) else None
    if (
        not isinstance(path, list)
        or not 1 <= len(path) <= 16
        or not all(
            isinstance(level, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,62}", level)
            for level in path
        )
    ):
        raise ValueError(f"Invalid or missing namespace for {repository}")
    return "\x1f".join(path)


def resolve(env, name):
    """Use the verified Huron binding. Never grant access based on this file alone."""
    auth = env.get("CONSTELLATION_INSIGHTS_AUTH", "polaris")
    if auth not in {"polaris", "huron"}:
        raise ValueError("Expected polaris or huron authorization")
    report = env.get("CONSTELLATION_INSIGHTS_CATALOG")
    prefix = env.get("CONSTELLATION_INSIGHTS_PREFIX", "constellation")
    if auth == "huron":
        secure_endpoint(env["POLARIS_URL"])
        secure_endpoint(env["S3_ENDPOINT"])
        if not report:
            raise ValueError("Huron access requires a verified catalog report")
    if not report and (discovery := env.get("CONSTELLATION_INSIGHTS_DISCOVERY_MAP")):
        if env.get("CONSTELLATION_INSIGHTS_WORKLOAD") != "reader":
            raise ValueError("Inventory is read-only")
        registered = f"{prefix}_{name}"
        namespace = _namespace(json.loads(discovery), registered)
        return {**env, "NAMESPACE": namespace}, registered
    if not report:
        return env, f"{prefix}_{name}"
    document = json.loads(Path(report).read_bytes())
    if document.get("verified") is not True or document.get("changes") != []:
        raise ValueError("Verify the Huron catalog before selection")
    route = document["route"]
    if not re.fullmatch("[a-f0-9]{64}", route["binding_fingerprint"]):
        raise ValueError("Missing Huron binding fingerprint")
    target = {
        "POLARIS_REALM": route["realm"],
        "CATALOG": route["catalog"],
        "NAMESPACE": route["namespace"],
        "CONSTELLATION_INSIGHTS_PREFIX": route["prefix"],
    }
    if any(k in env and env[k] != v for k, v in target.items()):
        raise ValueError("Huron and Polaris deployments do not match")
    registered = f"{route['prefix']}_{name}"
    allowed = set(route["repositories"])
    if env.get("CONSTELLATION_INSIGHTS_WORKLOAD") == "writer":
        allowed.update(route["operational_repositories"])
    if registered not in allowed:
        raise LookupError(f"Repository {registered} is outside the Huron catalog route")
    if "repository_namespaces" in route:
        target["NAMESPACE"] = _namespace(route["repository_namespaces"], registered)
    return {**env, **target, "_binding": route["binding_fingerprint"]}, registered


def deployment_route(report):
    """Keep only the reviewed routing data in the worker and reader mounts."""
    from constellation_insights.config.catalog import ROOT

    document = json.loads(Path(report).read_bytes())
    route = document["route"]
    prefix = route["prefix"]
    if not re.fullmatch(r"[a-z][a-z0-9_]*", prefix):
        raise ValueError("Invalid catalog prefix")
    sources = (ROOT / "sources").glob("*/source.toml")
    expected = {
        f"{prefix}_atlas",
        *(f"{prefix}_source_{p.parent.name}" for p in sources),
    }
    if (
        route["repositories"] != sorted(expected)
        or route["operational_repositories"] != [f"{prefix}_runs", f"{prefix}_state"]
        or document["binding_fingerprint"] != route["binding_fingerprint"]
        or document["changes"] != []
        or document["verified"] is not True
        or not re.fullmatch("[a-f0-9]{64}", route["binding_fingerprint"])
    ):
        raise ValueError("Verify the complete Huron inventory before deployment")
    fields = (
        "realm",
        "catalog",
        "namespace",
        "prefix",
        "binding_fingerprint",
        "repositories",
        "operational_repositories",
    )
    if "repository_namespaces" in route:
        mapping = route["repository_namespaces"]
        names = expected.union(route["operational_repositories"])
        if not isinstance(mapping, dict) or mapping.keys() != names:
            raise ValueError("Verify every repository namespace before deployment")
        for name in names:
            _namespace(mapping, name)
        if mapping[f"{prefix}_atlas"] != [route["namespace"]]:
            raise ValueError("Unexpected atlas namespace")
        fields += ("repository_namespaces",)
    return {"verified": True, "changes": [], "route": {k: route[k] for k in fields}}
