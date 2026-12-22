"""Icechunk Generic Tables on RustFS, with Polaris-vended credentials.

Use the same settings and delegation API as the lakehouse Airflow and Hub
clients. Readers can outlive an STS grant, so give Icechunk a refresh callback.
"""

import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen

import icechunk as ic

from . import huron
from .mode import enabled

__all__ = ["enabled", "repository"]


def _settings():
    if (
        "MARIMOHUB_WORKSPACE_DIR" in os.environ
        and "POLARIS_URL" not in os.environ
        and "CONSTELLATION_INSIGHTS_AUTH" not in os.environ
        and "CONSTELLATION_INSIGHTS_CATALOG" not in os.environ
    ):
        path = Path(os.environ["MARIMOHUB_WORKSPACE_DIR"]) / "lakehouse.env"
        return dict(
            line.split("=", 1) for line in path.read_text().splitlines() if "=" in line
        )
    return os.environ


def _request(env, path, *, body=None, missing=()):
    origin = env["POLARIS_URL"].rstrip("/")
    headers = {"Polaris-Realm": env["POLARIS_REALM"], "Accept": "application/json"}
    external = env.get("CONSTELLATION_INSIGHTS_AUTH") == "huron"
    if external:
        token = huron.token(env)
    else:
        form = urlencode(
            {
                "grant_type": "client_credentials",
                "client_id": env["POLARIS_CLIENT_ID"],
                "client_secret": env["POLARIS_CLIENT_SECRET"],
                "scope": "PRINCIPAL_ROLE:ALL",
            }
        ).encode()
        auth = Request(
            origin + "/api/catalog/v1/oauth/tokens", data=form, headers=headers
        )
        with urlopen(auth, timeout=30) as response:
            token = json.load(response)["access_token"]
    headers |= {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Polaris-Icechunk-Repository-Access-Delegation": "vended-credentials",
    }
    if external and "/credentials?" in path:
        del headers["Polaris-Icechunk-Repository-Access-Delegation"]
    data = None if body is None else json.dumps(body).encode()
    try:
        request = Request(origin + path, data=data, headers=headers)
        if external:
            return huron.request_json(request)
        with urlopen(request, timeout=30) as response:
            return json.load(response)
    except HTTPError as exc:
        if exc.code not in missing:
            raise
        return None


def _route(env):
    # A credential refresh can occur in another process. Keep route identity
    # stable across the handoff without capturing secrets in the callback.
    return tuple(
        env.get(k)
        for k in (
            "POLARIS_URL",
            "POLARIS_REALM",
            "CATALOG",
            "NAMESPACE",
            "S3_ENDPOINT",
            "CONSTELLATION_INSIGHTS_PREFIX",
            "CONSTELLATION_INSIGHTS_AUTH",
            "CONSTELLATION_INSIGHTS_WORKLOAD",
            "_binding",
        )
    )


class _Credentials:
    def __init__(self, path, first, name, location, route):
        self.route = route
        self.name = name
        self.location = location
        self.path = path
        self.first = first

    def __call__(self):
        # scatter_initial_credentials consumes the first grant before Icechunk
        # pickles this callback. Never serialize the Polaris client secret.
        info, self.first = self.first, None
        env, _ = huron.resolve(_settings(), self.name)
        if _route(env) != self.route:
            raise ValueError("Catalog route changed. Reopen the repository.")
        external = env.get("CONSTELLATION_INSIGHTS_AUTH") == "huron"
        if info is None:
            path = self.path.replace("?", "/credentials?", 1) if external else self.path
            info = _request(env, path)
        (grant,) = info["storage-access-configs"]
        keys = grant["config"]
        expires = int(keys["s3.session-token-expires-at-ms"]) / 1000
        if external and (
            grant["prefix"] != self.location
            or not 0 < expires - datetime.now(UTC).timestamp() <= 12
        ):
            raise ValueError("Invalid Huron storage lease")
        return ic.S3StaticCredentials(
            keys["s3.access-key-id"],
            keys["s3.secret-access-key"],
            keys["s3.session-token"],
            datetime.fromtimestamp(expires, UTC),
        )


def repository(name: str, *, write=False, create=False) -> ic.Repository | None:
    """Resolve a registered location. Only actual writers may initialize a repo."""
    logical = name
    env, name = huron.resolve(_settings(), logical)
    if (
        (create or write)
        and (
            env.get("CONSTELLATION_INSIGHTS_CATALOG")
            or env.get("CONSTELLATION_INSIGHTS_DISCOVERY_MAP")
        )
        and env.get("CONSTELLATION_INSIGHTS_WORKLOAD") != "writer"
    ):
        raise PermissionError("Use the Airflow writer for publication")
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        raise ValueError(
            "Invalid Polaris repository name or CONSTELLATION_INSIGHTS_PREFIX"
        )
    catalog, namespace = env["CATALOG"], env["NAMESPACE"]
    base = (
        f"/api/catalog/polaris/v1/{quote(catalog, safe='')}/namespaces/"
        f"{quote(namespace, safe='')}/icechunk-repositories"
    )
    mode = "read-write" if write or create else "read"
    path = f"{base}/{name}?access-mode={mode}"
    info = _request(env, path, missing=(404,))
    if info is None:
        if not create:
            return None
        if env.get("CONSTELLATION_INSIGHTS_CATALOG"):
            raise LookupError(f"Missing approved registration {name}")
        location = f"s3://{env['S3_BUCKET']}/{namespace}/{name}/"
        info = _request(
            env, base, body={"name": name, "location": location}, missing=(409,)
        )
        if info is None:  # concurrent registration
            info = _request(env, path)
    location = urlsplit(info["repository"]["location"])
    if location.scheme != "s3" or not location.netloc or not location.path.strip("/"):
        raise ValueError(f"Invalid S3 location for {name}")
    endpoint = env["S3_ENDPOINT"]  # host, Airflow and Hub use different routes
    storage = ic.s3_storage(
        bucket=location.netloc,
        prefix=location.path.strip("/") + "/",
        region=info["storage-access-configs"][0]["config"]["client.region"],
        endpoint_url=endpoint,
        allow_http=endpoint.startswith("http://"),
        force_path_style=True,
        get_credentials=_Credentials(
            path, info, logical, info["repository"]["location"], _route(env)
        ),
        scatter_initial_credentials=True,
    )
    return (
        ic.Repository.open_or_create(storage) if create else ic.Repository.open(storage)
    )
