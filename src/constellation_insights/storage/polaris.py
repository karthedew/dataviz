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


def enabled() -> bool:
    mode = os.getenv("CONSTELLATION_INSIGHTS_STORAGE")
    if mode is None:
        workspace = os.getenv("MARIMOHUB_WORKSPACE_DIR")
        return "POLARIS_URL" in os.environ or bool(
            workspace and (Path(workspace) / "lakehouse.env").is_file()
        )
    if mode not in ("local", "polaris"):
        raise ValueError("CONSTELLATION_INSIGHTS_STORAGE must be local or polaris")
    return mode == "polaris"


def _settings():
    if "MARIMOHUB_WORKSPACE_DIR" in os.environ and "POLARIS_URL" not in os.environ:
        path = Path(os.environ["MARIMOHUB_WORKSPACE_DIR"]) / "lakehouse.env"
        return dict(
            line.split("=", 1) for line in path.read_text().splitlines() if "=" in line
        )
    return os.environ


def _request(env, path, *, body=None, missing=()):
    origin = env["POLARIS_URL"].rstrip("/")
    headers = {"Polaris-Realm": env["POLARIS_REALM"], "Accept": "application/json"}
    form = urlencode(
        {
            "grant_type": "client_credentials",
            "client_id": env["POLARIS_CLIENT_ID"],
            "client_secret": env["POLARIS_CLIENT_SECRET"],
            "scope": "PRINCIPAL_ROLE:ALL",
        }
    ).encode()
    auth = Request(origin + "/api/catalog/v1/oauth/tokens", data=form, headers=headers)
    with urlopen(auth, timeout=30) as response:
        token = json.load(response)["access_token"]
    headers |= {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Polaris-Icechunk-Repository-Access-Delegation": "vended-credentials",
    }
    data = None if body is None else json.dumps(body).encode()
    try:
        with urlopen(
            Request(origin + path, data=data, headers=headers), timeout=30
        ) as response:
            return json.load(response)
    except HTTPError as exc:
        if exc.code not in missing:
            raise
        return None


class _Credentials:
    def __init__(self, path, first):
        self.path = path
        self.first = first

    def __call__(self):
        # scatter_initial_credentials consumes the first grant before Icechunk
        # pickles this callback. Never serialize the Polaris client secret.
        info, self.first = self.first, None
        if info is None:
            info = _request(_settings(), self.path)
        keys = info["storage-access-configs"][0]["config"]
        expires = int(keys["s3.session-token-expires-at-ms"]) / 1000
        return ic.S3StaticCredentials(
            keys["s3.access-key-id"],
            keys["s3.secret-access-key"],
            keys["s3.session-token"],
            datetime.fromtimestamp(expires, UTC),
        )


def repository(name: str, *, write=False, create=False) -> ic.Repository | None:
    """Resolve a registered location. Only actual writers may initialize a repo."""
    prefix = os.getenv("CONSTELLATION_INSIGHTS_PREFIX", "constellation")
    name = f"{prefix}_{name}"
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        raise ValueError(
            "Invalid Polaris repository name or CONSTELLATION_INSIGHTS_PREFIX"
        )
    env = _settings()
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
        get_credentials=_Credentials(path, info),
        scatter_initial_credentials=True,
    )
    return (
        ic.Repository.open_or_create(storage) if create else ic.Repository.open(storage)
    )
