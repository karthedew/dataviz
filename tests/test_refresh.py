import json
import shutil
from datetime import UTC, datetime, timedelta

import pytest

from constellation_insights.config.registry import load_registry
from constellation_insights.publishing import jobs
from constellation_insights.storage import live
from constellation_insights.storage.store import SAMPLES, Atlas, repository


def test_refresh_dry_run_retry_and_failed_batches(tmp_path, monkeypatch):
    path = tmp_path / "store"
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORE", str(path))
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_SNAPSHOT", raising=False)
    registry = tmp_path / "registry"
    group = registry / "example"
    group.mkdir(parents=True)
    file = group / "constellation.toml"
    file.write_text(
        'name="Example"\nagency="NOAA"\n[satellites.60133]\nname="GOES-19"\n'
    )

    def refresh(**kwargs):
        return jobs.refresh(registry=registry, **kwargs)

    check = refresh(source=SAMPLES, dry_run=True)
    assert check["satellites"] == 1
    assert not path.exists()
    first = refresh(source=SAMPLES)
    assert first["changed"]
    repo = repository()
    end = datetime.fromisoformat(first["end"])
    source = tmp_path / "staged"
    shutil.copytree(SAMPLES, source, ignore=shutil.ignore_patterns("storms.json"))
    assert Atlas(repo).storms() is not None
    current = refresh(source=source, end=end)
    assert current["changed"] and Atlas(repo).storms() is None
    assert refresh(source=source, end=end) == {**current, "changed": False}
    with pytest.raises(ValueError, match="delayed"):
        jobs.publish(repo, source, load_registry(registry), end - timedelta(hours=1))
    with pytest.raises(ValueError, match="cutoff"):
        refresh(source=source, end=end + timedelta(hours=1))
    file = source / "volcano_events.json"
    data = json.loads(file.read_bytes())
    data.pop("earthquake")
    file.write_text(json.dumps(data))
    with pytest.raises(TypeError, match="Missing regional"):
        refresh(source=source)
    shutil.copyfile(SAMPLES / file.name, file)
    file = source / "stations.json"
    stations = json.loads(file.read_bytes())
    stations["stations"][0]["lon"] = 900
    file.write_text(json.dumps(stations))
    with pytest.raises(ValueError, match="longitude"):
        refresh(source=source)

    def offline(*args):
        raise RuntimeError("unavailable")

    monkeypatch.setattr(jobs, "collect", offline)
    with pytest.raises(RuntimeError, match="unavailable"):
        jobs.refresh(end=end)
    assert repo.lookup_branch("main") == current["snapshot"]


def test_cutoff_requires_whole_utc_hours():
    assert jobs.cutoff(datetime.fromisoformat("2026-12-15T22:00:00-07:00")) == datetime(
        2026, 12, 16, 5, tzinfo=UTC
    )
    for stamp in ("2026-12-15T22:00", "2026-12-15T22:02Z"):
        with pytest.raises(ValueError):
            jobs.cutoff(datetime.fromisoformat(stamp))


def test_marimo_invalidates_once_per_publication(monkeypatch, tmp_path):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORE", str(tmp_path / "store"))
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_SNAPSHOT", raising=False)
    updates = []
    monkeypatch.setattr(live.mo, "running_in_notebook", lambda: True)
    monkeypatch.setattr(
        live.mo, "state", lambda initial: (lambda: initial, updates.append)
    )
    monkeypatch.setattr(live.mo.ui, "refresh", lambda **kwargs: kwargs)
    read, timer = live.watch_snapshots()
    assert timer["default_interval"] == "1m"
    timer["on_change"](1)
    assert not updates
    session = repository().writable_session("main")
    import zarr

    zarr.open_group(session.store, mode="a").attrs["revision"] = 1
    new = session.commit("Test publication")
    timer["on_change"](2)
    timer["on_change"](3)
    assert [atlas.snapshot for atlas in updates] == [new]
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_SNAPSHOT", read().snapshot)
    assert live.watch_snapshots()[0] is Atlas
