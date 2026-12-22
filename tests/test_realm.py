"""Run the local Polaris rollout against shell fixtures, without a Kubernetes client."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SITE = b"FAKE=offline-fixture\nLAKEHOUSE_REALMS=Nebula,Raw\nPOLARIS_REALM=Raw\n"
TEMPLATE = """apiVersion: batch/v1
kind: Job
metadata:
  name: polaris-bootstrap
  namespace: lakehouse
spec:
  template:
    spec:
      containers:
        - name: bootstrap
          image: ADMIN_IMAGE
          args:
            - bootstrap
BOOTSTRAP_ARGS
          env:
            - name: ROOT_CLIENT_SECRET
              valueFrom: {secretKeyRef: {name: lakehouse, key: root-client-secret}}
"""
DRIVER = r"""
set -euo pipefail
lake=$HOME/repo/lakehouse
CI_PRIVATE=$HOME/private
kube=(kubectl --kubeconfig "$lake/k8s/kubeconfig" --context kind-lakehouse --request-timeout=15s)
stop() { echo "$*" >&2; exit 1; }
probe() {
    [[ $1 == 8182/q/health/ready ]] || exit 15
    if [[ $FAIL == concurrent ]]; then echo "# external edit" >> "$lake/.env"; fi
    [[ $FAIL != probe ]]
}
helm() {
    [[ $* == "--kubeconfig $lake/k8s/kubeconfig --kube-context kind-lakehouse -n lakehouse "* ]] || exit 20
    shift 6
    echo "$*" >> "$HOME/commands"
    case $1 in
        list)
            version=1.9.0-SNAPSHOT
            if [[ $FAIL == chart ]]; then version=other; fi
            echo "[{\"name\":\"polaris\",\"chart\":\"polaris-$version\",\"revision\":\"$(cat "$HOME/revision")\"}]"
            ;;
        get)
            echo "{\"realmContext\":{\"type\":\"default\",\"realms\":$(cat "$HOME/realms")}}"
            ;;
        upgrade)
            [[ $2 == polaris && $3 == "$HOME/repo/polaris/helm/polaris" &&
               $4 == --reuse-values && $5 == --set-json &&
               $6 == 'realmContext.realms=["Nebula","Raw","datalake"]' &&
               $7 == --atomic ]] || exit 21
            [[ $FAIL != helm ]] || return 1
            echo 12 > "$HOME/revision"
            echo "${6#*=}" > "$HOME/realms"
            ;;
        rollback)
            [[ $2 == polaris && $3 == 11 ]] || exit 22
            echo '["Nebula","Raw"]' > "$HOME/realms"
            ;;
        *) exit 23 ;;
    esac
}
kubectl() {
    [[ $* == "--kubeconfig $lake/k8s/kubeconfig --context kind-lakehouse "* &&
       $* == *" -n lakehouse "* ]] || exit 25
    echo "$*" >> "$HOME/commands"
    case "$*" in
        *" get job polaris-bootstrap "*) echo lakehouse/polaris-admin-tool:generic-table ;;
        *" create -f - "*) cat > "$HOME/job"; echo job.batch/polaris-bootstrap-datalake-abc ;;
        *" wait --for=condition=complete job.batch/polaris-bootstrap-datalake-abc "*) [[ $FAIL != job ]] ;;
        *" rollout status deployment/polaris "*) [[ $FAIL != rollout ]] ;;
        *) exit 26 ;;
    esac
}
source deploy/realm.sh
ensure_realm
"""


@pytest.fixture
def rollout(tmp_path):
    chart = tmp_path / "repo/polaris/helm/polaris"
    chart.mkdir(parents=True)
    (chart / "Chart.yaml").write_text("name: polaris\nversion: 1.9.0-SNAPSHOT\n")
    lake = tmp_path / "repo/lakehouse"
    (lake / "k8s").mkdir(parents=True)
    (lake / "k8s/bootstrap-job.yaml").write_text(TEMPLATE)
    (lake / ".env").write_bytes(SITE)
    (tmp_path / "revision").write_text("11")
    (tmp_path / "realms").write_text('["Nebula","Raw"]')

    def run(fail=""):
        result = subprocess.run(
            ["bash", "-c", DRIVER],
            env={"PATH": os.environ["PATH"], "HOME": str(tmp_path), "FAIL": fail},
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        assert (result.returncode != 0) == bool(fail), result.stdout + result.stderr
        log = (tmp_path / "commands").read_text()
        assert "offline-fixture" not in log + result.stdout + result.stderr
        return log

    return run


def test_add_one_realm_preserves_order_credentials_and_previous_jobs(rollout, tmp_path):
    log = rollout()
    job = (tmp_path / "job").read_text()
    assert job.count("--realm=") == 1 and "--realm=datalake" in job
    assert "--credential=datalake,$(ROOT_CLIENT_ID),$(ROOT_CLIENT_SECRET)" in job
    assert "generateName: polaris-bootstrap-datalake-" in job
    assert "secretKeyRef: {name: lakehouse, key: root-client-secret}" in job
    assert "delete" not in log and "restart" not in log
    (backup,) = (tmp_path / "private").glob("realm.*")
    assert (backup / "lakehouse.env").read_bytes() == SITE
    assert (backup / "lakehouse.env").stat().st_mode & 0o077 == 0
    envfile = tmp_path / "repo/lakehouse/.env"
    assert envfile.read_bytes() == SITE.replace(b"Nebula,Raw", b"Nebula,Raw,datalake")
    assert envfile.stat().st_mode & 0o077 == 0
    log = rollout()
    assert log.count("upgrade polaris") == log.count("create -f") == 1


@pytest.mark.parametrize(
    "failure", ["job", "helm", "rollout", "probe", "concurrent", "chart"]
)
def test_failed_rollout_preserves_environment_and_rolls_back_routing(
    rollout, tmp_path, failure
):
    log = rollout(failure)
    extra = b"# external edit\n" if failure == "concurrent" else b""
    assert (tmp_path / "repo/lakehouse/.env").read_bytes() == SITE + extra
    assert not list((tmp_path / "repo/lakehouse").glob(".env.realms.*"))
    assert ("rollback polaris 11" in log) == (
        failure in {"rollout", "probe", "concurrent"}
    )
    assert ("upgrade polaris" in log) == (failure not in {"job", "chart"})
    assert ("create -f" in log) == (failure != "chart")


def test_divergent_defaults_are_never_reordered(rollout, tmp_path):
    (tmp_path / "realms").write_text('["Raw","Nebula"]')
    log = rollout("conflict")
    assert "create -f" not in log
    assert "upgrade polaris" not in log
