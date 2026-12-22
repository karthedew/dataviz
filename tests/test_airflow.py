"""Exercise the installed scheduler bundle separately from the checkout."""

import ast
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta

import icechunk as ic
import pytest

from constellation_insights.collection import pipeline
from constellation_insights.publishing import jobs, weekly
from constellation_insights.storage import lake, polaris, store
from constellation_insights.storage.contract import build
from scripts.install_dags import install


def test_installed_bundle_supports_the_task_cli_without_a_checkout(tmp_path):
    unrelated = tmp_path / "unrelated.py"
    unrelated.write_text("# another DAG")
    install(tmp_path)
    bundle = tmp_path / "constellation"
    (bundle / "stale.py").touch()
    install(tmp_path)
    assert unrelated.read_text() == "# another DAG"
    assert not (bundle / "stale.py").exists()
    assert (bundle / "constellation-insights.toml").is_file()
    dag = bundle / "dags/constellation.py"
    ast.parse(dag.read_text(), feature_version=(3, 13))
    assert [p for p in (bundle / "dags").rglob("*.py")] == [dag]
    code = """
import sys
from pathlib import Path
sys.path.insert(0, "src")
from constellation_insights import __main__
assert Path(__main__.__file__).is_relative_to(Path.cwd())
__main__.main()
"""
    env = {k: v for k, v in os.environ.items() if k in {"PATH", "HOME", "LANG"}}
    env["CONSTELLATION_INSIGHTS_STORAGE"] = "polaris"

    def run(*args):
        return json.loads(
            subprocess.check_output(
                [sys.executable, "-IB", "-c", code, *args],
                cwd=bundle,
                env=env,
                timeout=45,
            )
        )

    assert "lightning" in run("validate")["phenomenologies"]
    plan = run("pipeline", "plan")
    assert {feed["source"] for feed in plan} == {
        p.name for p in (bundle / "sources").iterdir()
    }


def test_installer_leaves_unmanaged_directory_alone(tmp_path):
    bundle = tmp_path / "constellation"
    bundle.mkdir()
    with pytest.raises(ValueError, match="not a generated bundle"):
        install(tmp_path)
    assert not list(bundle.iterdir())


def test_remote_maintenance_preview_opens_only_existing_repos_read_only(monkeypatch):
    now = datetime.now(UTC)
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORAGE", "polaris")
    names = []

    def absent(name, *, write=False, create=False):
        assert not write and not create
        names.append(name)

    monkeypatch.setattr(polaris, "repository", absent)
    report = pipeline.gc(now, dry_run=True)
    assert all(not entry for entry in report.values())
    assert {"source_noaa_glm", "state", "runs", "atlas"} <= set(names)
    assert pipeline.ATTEMPTS.keep == timedelta(days=365)


def test_remote_expiry_refuses_missing_source_configuration(monkeypatch, tmp_path):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORAGE", "polaris")
    monkeypatch.setattr(pipeline, "ROOT", tmp_path)
    assert "365d" in pipeline.gc()["declarations"]["error"]


def test_maintenance_previews_attempts_without_changing_status_or_history(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORAGE", "local")
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_LAKE", str(tmp_path / "lake"))
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORE", str(tmp_path / "absent"))
    now = datetime(2026, 12, 16, 12, tzinfo=UTC)
    archive = pipeline.ATTEMPTS
    records = [
        pipeline._row(
            pipeline.RunResult(f"run-{days}", "test", now - timedelta(days=days))
        )
        for days in (366, 365)
    ]
    columns = {name: [row[name] for row in records] for name in records[0]}
    rows, rejects = build(archive, columns)
    assert not rejects
    lake.write("_runs", {"attempts": rows}, {"attempts": archive}, meta={})
    preview = pipeline.gc(now, dry_run=True)
    assert preview["_runs"]["dropped"] == ["_runs/attempts/2025-12-15"]
    assert lake.Lake().status() == {}
    assert lake.Lake().info("_runs/attempts").rows == 2
    report = pipeline.gc(now)
    assert report["_runs"]["dropped"] == preview["_runs"]["dropped"]
    assert lake.Lake().read("_runs/attempts").run.values.tolist() == ["run-365"]
    assert not (tmp_path / "absent").exists()


def test_midnight_remote_publication_leaves_pruning_for_maintenance(monkeypatch):
    repo = ic.Repository.create(ic.in_memory_storage())
    old = "atlas-day-2020-01-01"
    repo.create_tag(old, repo.lookup_branch("main"))
    stamp = datetime(2026, 12, 16, tzinfo=UTC)
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORAGE", "polaris")
    monkeypatch.setattr(jobs, "cutoff", lambda value=None: stamp)
    monkeypatch.setattr(jobs, "repository", lambda **kwargs: repo)
    monkeypatch.setattr(weekly, "build", lambda *args: {})
    monkeypatch.setattr(jobs, "validate_window", lambda *args: stamp)
    monkeypatch.setattr(
        jobs, "_thin", lambda *args: pytest.fail("publication pruned data")
    )

    def publish(*args, **kwargs):
        snapshot = repo.writable_session("main").commit("new week", allow_empty=True)
        return {"snapshot": snapshot}

    monkeypatch.setattr(jobs, "publish", publish)
    result = jobs.publish_week()
    assert repo.list_tags() == {old, "atlas-day-2026-12-16"}
    assert repo.lookup_tag("atlas-day-2026-12-16") == result["snapshot"]


def test_live_revision_records_the_source_even_if_rows_are_unchanged():
    repo = ic.Repository.create(ic.in_memory_storage())

    def publish(pin):
        return store.ingest(repo, live=True, source_snapshots={"noaa_glm": pin})

    first = publish("A")
    second = publish("B")
    assert first != second == publish("B")
    assert store.Atlas(repo, first).publication["source_snapshots"] == {"noaa_glm": "A"}
    assert store.Atlas(repo, second).publication["source_snapshots"] == {
        "noaa_glm": "B"
    }


def test_publisher_reads_one_revision_of_collection_status(monkeypatch):
    repo = ic.Repository.create(ic.in_memory_storage())
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORAGE", "polaris")
    monkeypatch.setattr(polaris, "repository", lambda name, **kwargs: repo)
    with lake.edit_status() as status:
        status["batch"] = 1
    reader = lake.Lake()
    assert reader.status()["batch"] == 1
    pin = reader.pins["_state"]
    with lake.edit_status() as status:
        status["batch"] = 2
    assert reader.status()["batch"] == 1
    assert reader.pins["_state"] == pin
    assert lake.Lake().status()["batch"] == 2
