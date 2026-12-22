"""Exercise the deployment gates with a fake scheduler and a disposable mount."""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pytest

from scripts import airflow_writer as writer
from scripts.install_dags import install

ROOT = Path(__file__).resolve().parents[1]
ROUTE = {
    "realm": "datalake",
    "catalog": "constellation-insights",
    "namespace": "products",
    "prefix": "constellation",
}
WRITER = writer.ENDPOINTS | {
    "POLARIS_REALM": ROUTE["realm"],
    "CATALOG": ROUTE["catalog"],
    "NAMESPACE": ROUTE["namespace"],
    "S3_REGION": "us-east-1",
    "S3_BUCKET": "constellation-insights",
    "POLARIS_CLIENT_ID": "fixture-client",
    "POLARIS_CLIENT_SECRET": "fixture-private-value==",
}
PROFILE = "\n".join(f"{k}={v}" for k, v in WRITER.items())
KUBECTL = r"""#!/usr/bin/env python3
import json, os, subprocess, sys
from pathlib import Path
lake = Path.home() / "repo/lakehouse"
assert "fixture-private-value" not in " ".join(sys.argv)
piped = sys.argv[8] == "-i"
if piped:
    sys.argv.pop(8)
assert sys.argv[1:12] == ["--kubeconfig", str(lake / "k8s/kubeconfig"), "--context",
    "kind-lakehouse", "-n", "airflow", "exec", "deploy/airflow-scheduler", "-c", "scheduler", "--"]
cmd = sys.argv[12:]
state = Path.home() / "scheduler.json"
data = json.loads(state.read_text())
if cmd[0] == "sh" and cmd[3] == "mount":
    subprocess.run(["sha256sum", *cmd[4:]], cwd=lake / "dags/constellation", check=True)
elif cmd[0] == "sh" and cmd[3] == "worker":
    data["log"].append(cmd[4:])
elif cmd[0] == "sh" and cmd[3] in ("provision", "preview"):
    assert piped and sys.stdin.read() == (Path.home() / "private/writer.env").read_text()
    data["log"].append(cmd[4:] or ["provision"])
elif cmd[:3] == ["airflow","pools","set"]:
    assert cmd[3:5] == ["constellation_writer", "1"]
elif cmd[:2] == ["airflow", "dags"]:
    action, *args = cmd[2:]
    if action == "list":
        print(json.dumps([dict(dag_id=k,is_paused=str(v),
              fileloc="/opt/airflow/dags/constellation/dags/constellation.py")
              for k,v in data["paused"].items()]))
    elif action == "list-import-errors":
        print("[]")
    elif action == "list-runs":
        if args == ["--help"]:
            print("usage: list-runs dag_id")
        else:
            print(json.dumps(data["runs"].get(args[0], [])))
    elif action in ("pause", "unpause"):
        data["paused"][args[0]] = action == "pause"
        data["log"].append([action,args[0]])
    elif action == "trigger":
        assert args[0] == "-r" and not data["paused"][args[2]]
        data["log"].append(["trigger",args[2]])
        data["runs"][args[2]] = [dict(run_id=args[1],state="success",start_date="2026-12-22")]
    else:
        raise ValueError(cmd)
else:
    raise ValueError(cmd)
state.write_text(json.dumps(data))
"""


@pytest.mark.parametrize("dedicated", [False, True])
def test_airflow_release_requires_successful_gates_and_leaves_siblings_alone(
    tmp_path, dedicated
):
    dags = tmp_path / "repo/lakehouse/dags"
    dags.mkdir(parents=True)
    install(dags)
    bundle = dags / "constellation"
    (bundle / "previous").touch()
    legacy = bundle / "src/dataviz/lake.py"
    legacy.parent.mkdir()
    legacy.touch()
    private = tmp_path / "private"
    private.mkdir()
    names = ["constellation_atlas"]
    names += [
        "constellation_source_" + p.parent.name
        for p in ROOT.glob("sources/*/source.toml")
    ]
    route = {
        "realm": "Raw",
        "catalog": "lakehouse",
        "namespace": "demo",
        "prefix": "constellation",
        "binding_fingerprint": "a" * 64,
        "repositories": sorted(names),
        "operational_repositories": ["constellation_runs", "constellation_state"],
    }
    if dedicated:
        route.update(ROUTE)
        envfile = private / "writer.env"
        envfile.write_text(PROFILE)
        envfile.chmod(0o600)
    (private / "verified.json").write_text(
        json.dumps(
            {
                "route": route,
                "verified": True,
                "changes": [],
                "binding_fingerprint": route["binding_fingerprint"],
            }
        )
    )
    fake = tmp_path / "kubectl"
    fake.write_text(KUBECTL)
    fake.chmod(0o755)
    state = tmp_path / "scheduler.json"
    paused = {
        "constellation_" + k: k in {"seed", "backfill"}
        for k in ("poll", "publish", "repair", "maintenance", "seed", "backfill")
    }
    paused["constellation_other"] = False
    state.write_text(
        json.dumps(
            {
                "paused": paused,
                "log": [],
                "runs": {"constellation_poll": [{"state": "running"}]},
            }
        )
    )

    def run(action, ok=True):
        result = subprocess.run(
            [ROOT / "deploy/airflow.sh", action],
            check=False,
            env={
                "HOME": str(tmp_path),
                "CI_PRIVATE": str(private),
                "PATH": f"{tmp_path}:{os.environ['PATH']}",
            },
            capture_output=True,
            text=True,
            cwd=ROOT,
            timeout=30,
        )
        assert "fixture-private-value" not in result.stdout + result.stderr
        assert (result.returncode == 0) == ok, result.stdout + result.stderr
        return json.loads(state.read_text())

    data = run("drain", ok=False)
    backup = private / "airflow/current"
    assert (backup / "constellation/previous").is_file()
    assert (
        json.loads((backup / "paused.json").read_text())["constellation_poll"] is False
    )
    assert backup.stat().st_mode & 0o077 == 0
    run("install", ok=False)
    assert (bundle / "previous").exists()
    data["runs"].clear()
    state.write_text(json.dumps(data))
    run("drained")
    if dedicated:
        envfile.chmod(0o644)
        run("install", ok=False)
        assert legacy.exists()
        envfile.chmod(0o600)
    installed = run("install")
    assert (bundle / "catalog.json").stat().st_mode & 0o004
    assert (
        "writer_connection" in json.loads((bundle / "catalog.json").read_text())
    ) == dedicated
    assert (["provision"] in installed["log"]) == dedicated
    assert all(
        b"fixture-private-value" not in p.read_bytes()
        for p in bundle.rglob("*")
        if p.is_file()
    )
    run("resume", ok=False)
    run("poll")
    run("publish")
    data = run("status")
    log = data["log"]
    assert log.index(["pipeline", "gc", "--dry-run"]) < log.index(
        ["trigger", "constellation_poll"]
    )
    assert log.index(["publish", "--dry-run"]) < log.index(
        ["trigger", "constellation_publish"]
    )
    data["runs"]["constellation_publish"].append(
        {"start_date": "2026-12-23", "state": "failed"}
    )
    state.write_text(json.dumps(data))
    assert run("resume", ok=False)["paused"]["constellation_maintenance"]
    data["runs"]["constellation_publish"].pop()
    state.write_text(json.dumps(data))
    data = run("resume")
    assert data["paused"] == paused
    assert all("constellation_other" not in item for item in data["log"])
    data = run("rollback")
    assert legacy.exists()
    assert data["paused"] == paused | {"constellation_maintenance": True}
    assert not (bundle / "catalog.json").exists()


def test_dedicated_writer_connection_is_encrypted_and_resolved_only_for_this_task(
    tmp_path, monkeypatch, capsys
):
    key = "constellation_writer_" + "a" * 24
    document = {"writer_connection": key, "route": ROUTE}
    monkeypatch.setenv("POLARIS_REALM", "Raw")
    monkeypatch.setitem(
        sys.modules,
        "airflow.configuration",
        SimpleNamespace(conf=SimpleNamespace(get=lambda *a, **kw: "")),
    )
    with pytest.raises(ValueError, match="encryption"):
        writer.provision(document, WRITER)
    monkeypatch.setitem(
        sys.modules,
        "airflow.configuration",
        SimpleNamespace(conf=SimpleNamespace(get=lambda *a, **kw: "configured")),
    )
    monkeypatch.setattr(
        writer, "TemporaryDirectory", lambda **kw: TemporaryDirectory(dir=tmp_path)
    )
    records = {}

    def airflow(args, *, stdout, stderr, check):
        assert stdout == stderr == subprocess.DEVNULL
        assert "fixture-private-value" not in " ".join(args)
        if args[:3] == ["airflow", "connections", "import"]:
            records.update(json.loads(Path(args[3]).read_text()))
        else:
            assert args == ["airflow", "connections", "get", key]
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(writer.subprocess, "run", airflow)
    writer.provision(document, WRITER)
    assert not list(tmp_path.iterdir())
    assert set(records[key]) == {"conn_type", "password"}
    monkeypatch.setitem(
        sys.modules,
        "airflow.sdk",
        SimpleNamespace(
            Connection=SimpleNamespace(get=lambda k: SimpleNamespace(**records[k]))
        ),
    )
    assert writer.task_environment(document).items() >= WRITER.items()
    assert os.environ["POLARIS_REALM"] == "Raw"
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize(
    "bad",
    [
        PROFILE.replace("datalake", "Raw"),
        PROFILE.replace("polaris.lakehouse", "external"),
        PROFILE + "\nPATH=/x",
        PROFILE + "\nNAMESPACE=products",
    ],
)
def test_writer_rejects_mismatched_or_unexpected_settings_without_values(bad):
    with pytest.raises(ValueError) as failure:
        writer.profile(bad, ROUTE)
    assert "fixture-private-value" not in str(failure.value)
