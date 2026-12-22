"""Exercise the installed-site startup path with private, disposable command fixtures."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

COMMAND = """#!/usr/bin/env bash
set -eu
echo "${0##*/} $*" >> "$HOME/calls"
case "${0##*/} $*" in
    'git branch --show-current') echo develop ;;
    'git -C '*rev-parse*) echo 41f12eaaa735 ;;
    'docker context inspect '*) echo unix:///var/run/docker.sock ;;
    'docker version '*) echo 27.2 ;;
    'docker inspect '*State.Status*) echo "${NODE:-exited}" ;;
    'docker inspect '*lakehouse-data*) echo "$HOME/data" ;;
    'docker start lakehouse-control-plane'|'docker volume inspect '*|'docker build '*) ;;
    'docker ps '*) echo lakehouse-control-plane ;;
    'docker compose '*" start net postgres keycloak api web"*) ;;
    'docker compose '*" ps -aq dataviz") ;;
    'docker compose '*" up -d --no-deps --wait --wait-timeout 240 dataviz") touch "$HOME/up" ;;
    'kubectl '*"--context kind-lakehouse "*)
        case "$*" in
            *"config view"*) echo https://127.0.0.1:37587 ;;
            *"get svc web"*) echo datalake-proxy ;;
            *"get deployment rustfs "*) echo "${RUSTFS:-0}" ;;
            *"get deployment "*) echo 1 ;;
            *"get node "*|*"wait --for="*|*"rollout status "*|*"scale deployment/rustfs "*) ;;
            *) exit 7 ;;
        esac ;;
    'curl '*8766*) test -f "$HOME/up" && echo '{"live":true,"snapshot":"fresh"}' || exit 7 ;;
    'curl '*8080*) echo '{"scheduler":{"status":"healthy"}}' ;;
    'curl '*) ;;
    *) exit 7 ;;
esac
"""


@pytest.fixture
def start(tmp_path):
    root = tmp_path / "dataviz"
    deploy = root / "deploy"
    deploy.mkdir(parents=True)
    for script in ("stack", "start.sh"):
        shutil.copy(Path(__file__).resolve().parents[1] / "deploy" / script, deploy)
    status = deploy / "airflow.sh"
    status.write_text('#!/bin/sh\ntest "$1" = status\n')
    status.chmod(0o755)
    for program in ("docker", "kubectl", "git", "curl"):
        command = tmp_path / program
        command.write_text(COMMAND)
        command.chmod(0o755)
    for parent in ("postgres", "airflow/postgres"):
        version = tmp_path / "data" / parent / "18/docker/PG_VERSION"
        version.parent.mkdir(parents=True)
        version.write_text("18")
    (tmp_path / "data/rustfs/lakehouse").mkdir(parents=True)

    def run(*args, **env):
        result = subprocess.run(
            ["deploy/stack", "start", *args],
            check=False,
            env={
                "PATH": f"{tmp_path}:{os.environ['PATH']}",
                "HOME": str(tmp_path),
                **env,
            },
            text=True,
            cwd=root,
            capture_output=True,
            timeout=10,
        )
        return result, (tmp_path / "calls").read_text()

    return run


def test_start_recovers_stopped_node_and_scaled_down_rustfs(start):
    result, calls = start("--existing-reader")
    assert result.returncode == 0, result.stderr
    assert calls.index("docker start lakehouse-control-plane") < calls.index(
        "scale deployment/rustfs"
    )
    assert calls.index("9100/health") < calls.index("8182/q/health/ready")
    assert calls.index("13000/healthz") < calls.index("3000/healthz")
    assert "existing-reader.yaml" in calls and "fresh" in result.stdout
    assert all(
        term not in calls for term in ("migrate", "bootstrap", "delete", "restart")
    )


def test_start_never_selects_unverified_reader_by_default(start):
    result, calls = start(NODE="running", RUSTFS="1")
    assert result.returncode and "enrollment" in result.stderr
    assert "docker start" not in calls and "scale deployment" not in calls
    assert "docker build" not in calls


def test_verified_route_wins_over_initial_mode(start, tmp_path):
    catalog = tmp_path / "dataviz/.local/catalog/catalog.json"
    catalog.parent.mkdir(parents=True)
    catalog.write_text("{}")
    result, calls = start("--existing-reader")
    assert result.returncode == 0, result.stderr
    assert "existing-reader.yaml" not in calls


def test_missing_warehouse_stops_before_starting_node(start, tmp_path):
    (tmp_path / "data/rustfs/lakehouse").rmdir()
    result, calls = start("--existing-reader")
    assert result.returncode and "data mount" in result.stderr
    assert "docker start" not in calls and "scale deployment" not in calls
