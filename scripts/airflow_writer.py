"""Task-scoped Polaris credentials for the existing Airflow LocalExecutor."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ENDPOINTS = {
    "POLARIS_URL": "http://polaris.lakehouse.svc.cluster.local:8181",
    "S3_ENDPOINT": "http://rustfs.lakehouse.svc.cluster.local:9000",
}
ROUTE = {"POLARIS_REALM": "realm", "CATALOG": "catalog", "NAMESPACE": "namespace"}
KEYS = {
    *ENDPOINTS,
    *ROUTE,
    "S3_BUCKET",
    "S3_REGION",
    "POLARIS_CLIENT_ID",
    "POLARIS_CLIENT_SECRET",
}


def profile(text, route):
    """Accept only literal provider settings. Never source a shell program."""
    values = {}
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, _, value = line.partition("=")
        if key not in KEYS or key in values or not value or "\0" in value:
            raise ValueError("Malformed Airflow writer profile")
        values[key] = value
    expected = ENDPOINTS | {key: route[field] for key, field in ROUTE.items()}
    if set(values) != KEYS or any(values[k] != v for k, v in expected.items()):
        raise ValueError(
            "Writer must match the Kind endpoints and verified Polaris route"
        )
    return values


def validate_file(path, route):
    info = path.lstat()
    if (
        not path.is_file()
        or path.is_symlink()
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
    ):
        raise ValueError(
            "Use a private writer.env file owned by the operator (mode 0600)"
        )
    profile(path.read_text(), route)


def connection_id(document):
    key = document["writer_connection"]
    if not re.fullmatch("constellation_writer_[0-9a-f]{24}", key):
        raise ValueError("Invalid Constellation writer connection")
    return key


def writer_environment(values, route):
    # A writer for another catalog must never inherit the scheduler's route.
    return values | {
        "CONSTELLATION_INSIGHTS_AUTH": "polaris",
        "CONSTELLATION_INSIGHTS_PREFIX": route["prefix"],
    }


def task_environment(document):
    from airflow.sdk import Connection

    connection = Connection.get(connection_id(document))
    route = document["route"]
    return writer_environment(profile(connection.password, route), route)


def provision(document, values):
    """Import a new connection through the scheduler CLI without restarting pods."""
    from airflow.configuration import conf

    if not conf.get("core", "fernet_key", fallback="").strip():
        raise ValueError("Airflow connection encryption must be configured")
    key = connection_id(document)
    # Keep the complete profile in the encrypted field, including the client ID.
    payload = "\n".join(f"{k}={v}" for k, v in values.items())
    connection = {key: {"conn_type": "generic", "password": payload}}
    # The CLI infers JSON from the file extension. No secret in argv or the DAG mount.
    with TemporaryDirectory(dir="/dev/shm") as work:
        path = Path(work, "connection.json")
        path.write_text(json.dumps(connection))
        for args in (["import", str(path)], ["get", key]):
            result = subprocess.run(
                ["airflow", "connections", *args],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if result.returncode:
                raise RuntimeError(
                    "Could not install the Constellation writer connection"
                )


if __name__ == "__main__":
    document = json.loads(Path("catalog.json").read_text())
    values = profile(sys.stdin.read(), document["route"])
    if sys.argv[1] == "provision":
        provision(document, values)
    elif sys.argv[1] == "preview":
        os.environ.update(writer_environment(values, document["route"]))
        os.execvp(
            "uv",
            [
                "uv",
                "run",
                "--locked",
                "--no-dev",
                "constellation-insights",
                *sys.argv[2:],
            ],
        )
    else:
        raise SystemExit("Expected provision or preview")
