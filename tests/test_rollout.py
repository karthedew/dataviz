"""Exercise restart boundaries of the host rollout with disposable commands."""

import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

HARNESS = r"""
set -euo pipefail
export CI_PRIVATE="$PWD/private" CI_HURON_REV=develop
site="$PWD/site"
huron="$PWD/huron"
huron_python=/bin/true
python=/bin/true
base=(docker compose)
stop() { echo "$*" >&2; exit 1; }
source deploy/rollout.sh
git() { echo develop; }
capture() {
    if [[ "$1" == */installation.json ]]; then echo '{}' > "$1"
    else cp "$CI_PRIVATE/verified.json" "$1"; fi
}
docker() {
    case "$*" in
      'compose exec -T postgres'*) echo 1 ;;
      'compose ps -q '*) echo container ;;
      'image inspect '*) echo expected ;;
      'inspect '*) echo "${ACTUAL:-expected}" ;;
      *) exit 5 ;;
    esac
}
huron_cli() {
    case "$*" in
        '-o json describe org '*) echo '{"id":"org"}' ;;
        '-o json whoami') echo '{"roles":[{"role":"org_admin","scope_id":"org"}]}' ;;
        *) exit 4 ;;
    esac
}
catalog_site() { echo "$*" >> calls; }
ensure_realm() { echo realm >> calls; }
rollout
"""

COMMAND = r"""#!/usr/bin/env bash
set -euo pipefail
echo "$1" >> calls
if [[ "$1" == drain ]]; then
    mkdir -p private/airflow/current
    echo '{}' > private/airflow/current/paused.json
fi
if [[ "$1" == "${FAIL:-never}" ]]; then exit 10; fi
case "$1" in
    inventory)
        jq -n '{realm:"datalake",native_catalog:"earth-observations",repositories:[range(17)],
                repository_namespaces:[range(19)],publication:{live:true}}' > private/inventory.json
        echo '{}' > private/target.json ;;
    apply) jq -n '{binding:{},bindings:[range(32)]}' > private/applied.json ;;
    verify) echo '{"changes":[],"verified":true,"bindings":{},"route":{}}' > private/verified.json ;;
esac
"""


def run(tmp_path, **kwargs):
    deploy = tmp_path / "deploy"
    if not deploy.exists():
        deploy.mkdir()
        (tmp_path / "private").mkdir()
        (tmp_path / "site/private").mkdir(parents=True)
        (tmp_path / "site/private/api.env").touch()
        (tmp_path / "site/huron.yaml").touch()
        for name in ("realm.sh", "rollout.sh"):
            shutil.copy(ROOT / "deploy" / name, deploy / name)
        for cmd in ("stack", "airflow.sh", "helm", "kubectl", "uv"):
            (deploy / cmd).write_text(COMMAND)
            (deploy / cmd).chmod(0o755)
    env = {
        "HOME": str(tmp_path),
        "PATH": str(deploy) + ":" + os.environ["PATH"],
        **kwargs,
    }
    proc = subprocess.run(
        ["bash", "-c", HARNESS],
        check=False,
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        timeout=12,
    )
    return proc, (tmp_path / "calls").read_text().splitlines()


def test_upgrade_before_copy_and_verify_before_switch(tmp_path):
    result, calls = run(tmp_path, FAIL="verify")
    assert result.returncode and "install" not in calls
    result, calls = run(tmp_path)
    assert result.returncode == 0, result.stderr
    assert calls[:9] == [
        "preflight",
        "inspect",
        "build",
        "drain",
        "upgrade",
        "realm",
        "drained",
        "migrate --writers-paused",
        "drained",
    ]
    assert calls[-10:] == [
        "verify",
        "install",
        "poll",
        "publish",
        "inventory",
        "preview",
        "apply",
        "switch",
        "resume",
        "check",
    ]
    assert calls.count("migrate --writers-paused") == 1
    result, again = run(tmp_path)
    assert result.returncode == 0, result.stderr
    assert again == calls + ["check"]


def test_stop_on_wrong_image_and_retry_original_drain(tmp_path):
    result, calls = run(tmp_path, FAIL="drain")
    assert result.returncode and "upgrade" not in calls
    result, calls = run(tmp_path, ACTUAL="outdated")
    assert result.returncode and "does not match" in result.stderr
    assert calls[-2:] == ["redrain", "upgrade"]
    assert "realm" not in calls
