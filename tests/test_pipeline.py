import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_fetch import Feed

from constellation_insights.cli import legacy as cli
from constellation_insights.collection import adapter_host, fetch, pipeline
from constellation_insights.config import validate
from constellation_insights.config.declare import Column
from constellation_insights.storage.lake import Lake

NOW = datetime(2026, 12, 16, 12, 30, tzinfo=UTC)
CSV = "time,platform,value\n2026-12-16T12:00:00Z,G19,1\n2026-12-16T12:01:00Z,G18,2\n"

CONSTELLATION = """
name = "Demo"
agency = "NOAA"
[satellites.60133]
name = "GOES-19"
[satellites.51850]
name = "GOES-18"
"""
SOURCE = """
title = "Demo"
agency = "NOAA"
access = "open"
license = "Open"
url = "https://example.gov/"
hosts = ["feed.example.gov", "bucket.s3.amazonaws.com"]
every = "5m"
timeout = "20s"
max_mb_per_run = 0.01
max_mb_per_day = 1
"""
REQUEST = """
[[request]]
format = "csv"
dataset = "readings"
urls = ["https://feed.example.gov/{id}.csv"]
"""
READINGS = """
[[dataset]]
id = "readings"
title = "Readings"
frame = "space"
key = ["platform", "time"]
primary = "value"
keep = "30d"
sampling = { design = "complete" }
[dataset.columns]
time = {}
platform = { map = { G19 = "GOES-19", G18 = "GOES-18" } }
value = { units = "1" }
"""
# The same readings, taken from files that a ledger remembers.
SAMPLED = READINGS.replace(
    'design = "complete"', 'design = "windows", ledger = "granules"'
)
GRANULES = """
[[dataset]]
id = "granules"
title = "Files read"
frame = "space"
key = ["platform", "product", "object"]
version = "created"
primary = "latency_s"
keep = "30d"
sampling = { design = "complete" }
"""
ADAPTER = """# /// script
# requires-python = ">=3.14"
# dependencies = []
# ///
import json
import numpy as np


def decode(path, meta):
"""


@pytest.fixture
def feed(monkeypatch, tmp_path):
    feed = Feed()
    monkeypatch.setattr(fetch, "HTTPSConnection", feed.connect)
    monkeypatch.setattr(pipeline, "ROOT", tmp_path / "root")
    monkeypatch.setattr(pipeline, "PAUSE", 0)
    monkeypatch.setattr(pipeline, "RETRIES", (0, 0))
    monkeypatch.setattr(pipeline, "find_spec", lambda _: None)
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_LAKE", str(tmp_path / "lake"))
    group = tmp_path / "root/constellations/demo/constellation.toml"
    group.parent.mkdir(parents=True)
    group.write_text(CONSTELLATION)
    feed.root, feed.lake = tmp_path / "root", tmp_path / "lake"
    yield feed
    feed.close()


def declare(id, *parts, adapter=None, **changes):
    """Write a source, with top-level keys changed by name."""
    folder = pipeline.ROOT / "sources" / id
    folder.mkdir(parents=True, exist_ok=True)
    top = [
        line for line in SOURCE.splitlines() if line.partition(" ")[0] not in changes
    ]
    top += [f"{key} = {json.dumps(value)}" for key, value in changes.items()]
    if adapter:
        (folder / "adapter.py").write_text(ADAPTER + adapter)
        top.append('adapter = "adapter.py"')
    text = "\n".join([*top, *parts]).replace("{id}", id)
    (folder / "source.toml").write_text(text)


def plain(id, **changes):
    declare(id, REQUEST, READINGS, **changes)


def readings(id="demo"):
    rows = Lake().read(f"{id}/readings")
    return list(zip(rows["platform"].values.tolist(), rows["value"].values.tolist()))


def entry(id="demo"):
    return next(row for row in pipeline.status() if row["source"] == id)


def test_a_second_run_of_the_same_feed_changes_nothing(feed):
    plain("demo")
    feed.answers["feed.example.gov/demo.csv"] = (200, CSV.encode())
    first = pipeline.run_once("demo", now=NOW)
    assert (first.state, first.added, first.error) == ("ok", 2, None)
    assert first.changed == ("demo/readings",)
    assert first.requests == (("https://feed.example.gov/demo.csv", 200),)
    assert readings() == [("GOES-19", 1), ("GOES-18", 2)]
    snapshot = _snapshot("demo")
    second = pipeline.run_once("demo", now=NOW + timedelta(minutes=5))
    assert (second.state, second.added, second.revised) == ("ok", 0, 0)
    assert _snapshot("demo") == snapshot


def _snapshot(id):
    lake = Lake()
    lake.info(f"{id}/readings")
    return lake.pins[id]


def test_one_failing_source_leaves_the_others_committing(feed):
    for id in ("one", "two", "three", "broken"):
        plain(id)
        feed.answers[f"feed.example.gov/{id}.csv"] = (200, CSV.encode())
    feed.answers["feed.example.gov/broken.csv"] = (503,)
    results = {r.source: r for r in pipeline.run_due(threading.Event())}
    assert {id: r.state for id, r in results.items()} == {
        "one": "ok",
        "two": "ok",
        "three": "ok",
        "broken": "failed",
    }
    assert all(len(readings(id)) == 2 for id in ("one", "two", "three"))
    assert "503" in entry("broken")["error"]
    # Nothing is due again yet, so cron can call this as often as it likes.
    assert pipeline.run_due(threading.Event()) == []


def test_a_refused_source_is_not_asked_again_that_day(feed):
    plain("demo")
    feed.answers["feed.example.gov/demo.csv"] = (403, b"no")
    assert pipeline.run_once("demo", now=NOW).state == "blocked"
    again = pipeline.run_once("demo", now=NOW + timedelta(hours=23))
    assert again.state == "blocked"
    assert "403" in again.error
    assert len(feed.asked) == 1
    feed.answers["feed.example.gov/demo.csv"] = (200, CSV.encode())
    assert pipeline.run_once("demo", now=NOW + timedelta(hours=24)).state == "ok"
    assert entry()["error"] is None


def test_a_body_over_the_cap_commits_nothing(feed):
    extra = REQUEST.replace("{id}.csv", "big.csv")
    declare("demo", REQUEST, extra, READINGS)
    feed.answers["feed.example.gov/demo.csv"] = (200, CSV.encode())
    feed.answers["feed.example.gov/big.csv"] = (200, b"x" * 10_001)
    result = pipeline.run_once("demo", now=NOW)
    assert result.state == "failed"
    assert "max_mb_per_run" in result.error
    assert Lake().info("demo/readings") is None


def test_the_daily_cap_counts_every_attempt(feed):
    plain("demo", max_mb_per_day=0.0001)
    feed.answers["feed.example.gov/demo.csv"] = (200, CSV.encode())
    first = pipeline.run_once("demo", now=NOW)
    assert first.bytes == len(CSV)
    pipeline._flush(NOW, wait=False)
    second = pipeline.run_once("demo", now=NOW)
    # 100 bytes a day: the second download does not fit in what is left.
    assert (second.state, len(feed.asked)) == ("failed", 2)
    plain("demo", max_mb_per_day=0.00005)
    third = pipeline.run_once("demo", now=NOW)
    assert (third.state, len(feed.asked)) == ("capped", 2)
    assert entry()["next"] == "2026-12-17T00:00:00+00:00"
    tomorrow = pipeline.run_once("demo", now=NOW + timedelta(days=1))
    assert len(feed.asked) == 3, tomorrow


def test_failures_wait_longer_each_time_up_to_six_hours(feed):
    plain("demo")
    feed.answers["feed.example.gov/demo.csv"] = (500,)
    waits = []
    for _ in range(9):
        pipeline.run_once("demo", now=NOW)
        waits.append(datetime.fromisoformat(entry()["next"]) - NOW)
    for failures, wait in enumerate(waits, 1):
        planned = min(timedelta(minutes=5) * 2**failures, timedelta(hours=6))
        assert 0.8 * planned <= wait <= 1.2 * planned
    feed.answers["feed.example.gov/demo.csv"] = (200, CSV.encode())
    pipeline.run_once("demo", now=NOW)
    assert entry()["failures"] == 0
    assert entry()["next"] == (NOW + timedelta(minutes=5)).isoformat()


def test_unusable_rows_are_counted_and_the_rest_is_kept(feed):
    plain("demo")
    body = CSV + "2026-12-16T12:02:00Z,H9,3\n2026-12-16T12:03:00Z,G19,?\n"
    feed.answers["feed.example.gov/demo.csv"] = (200, body.encode())
    result = pipeline.run_once("demo", now=NOW)
    assert (result.state, result.added, result.quarantined) == ("ok", 2, 2)
    assert entry()["rejects"][0] == {
        "dataset": "readings",
        "column": "platform",
        "reason": "unknown or disabled platform",
        "rows": 1,
        "example": "H9",
    }


def test_an_empty_feed_is_a_success(feed):
    plain("demo")
    feed.answers["feed.example.gov/demo.csv"] = (200, CSV.splitlines()[0].encode())
    result = pipeline.run_once("demo", now=NOW)
    assert (result.state, result.added) == ("ok", 0)


def test_an_unchanged_file_is_asked_for_conditionally(feed):
    plain("demo")

    def conditional(handler):
        if handler.headers["If-None-Match"]:
            return 304, b""
        return 200, CSV.encode(), {"ETag": '"one"'}

    feed.answers["feed.example.gov/demo.csv"] = conditional
    states = [pipeline.run_once("demo", now=NOW) for _ in range(3)]
    assert [r.requests[0][1] for r in states] == [200, 304, 304]
    # Without the stored rows the whole file is needed again.
    shutil.rmtree(Lake().path / "demo")
    assert pipeline.run_once("demo", now=NOW).added == 2


def test_attempts_are_kept_and_committed_together(feed):
    plain("demo")
    feed.answers["feed.example.gov/demo.csv"] = (200, CSV.encode())
    pipeline.run_once("demo", now=NOW)
    pipeline._flush(NOW)
    pipeline.run_once("demo", now=NOW + timedelta(minutes=1))
    pipeline._flush(NOW + timedelta(minutes=1))
    assert Lake().read("_runs/attempts").sizes["obs"] == 1
    pipeline._flush(NOW + timedelta(minutes=6))
    rows = Lake().read("_runs/attempts")
    assert rows["source"].values.tolist() == ["demo", "demo"]
    assert rows["added"].values.tolist() == [2, 0]
    assert rows["bytes"].values.tolist() == [len(CSV)] * 2


def test_a_source_is_collected_by_one_process_at_a_time(feed):
    plain("demo")
    with pipeline._lock("demo.run"):
        assert pipeline.run_once("demo", now=NOW).state == "busy"
    assert feed.asked == []


def test_products_follow_a_commit_and_fail_on_their_own(feed, monkeypatch):
    plain("demo")
    feed.answers["feed.example.gov/demo.csv"] = (200, CSV.encode())
    told = []

    def materialize(changed, *, now):
        told.append((changed, now))
        raise RuntimeError("no such column")

    fake = SimpleNamespace(materialize=materialize)
    monkeypatch.setattr(pipeline, "find_spec", lambda _: True)
    monkeypatch.setitem(sys.modules, "constellation_insights.derive", fake)
    result = pipeline.run_once("demo", now=NOW)
    assert told == [({"demo/readings"}, NOW)]
    assert (result.state, result.added) == ("ok", 2)
    assert result.products_error == "RuntimeError: no such column"
    pipeline.run_once("demo", now=NOW)
    assert len(told) == 1, "nothing changed, so no product is out of date"


def test_missing_product_engine_reports_only_affected_products(tmp_path, monkeypatch):
    template = (
        Path(__file__).parent / "fixtures/valid/algorithms/freeze_onset/algorithm.toml"
    ).read_text()
    for id, source in (
        ("first", "demo/readings"),
        ("second", "derived/first"),
        ("unrelated", "other/readings"),
    ):
        folder = tmp_path / "algorithms" / id
        folder.mkdir(parents=True)
        folder.joinpath("algorithm.toml").write_text(
            template.replace(
                '["iem_metar/reports", "iem_metar/reports_3h"]',
                json.dumps([source]),
            )
        )
    monkeypatch.setattr(pipeline, "ROOT", tmp_path)
    monkeypatch.setattr(pipeline, "find_spec", lambda _: None)
    assert pipeline._derive(set(), NOW) is None
    assert pipeline._derive({"unlisted/readings"}, NOW) is None
    assert pipeline._derive({"demo/readings"}, NOW) == (
        "Derived products could not be updated because no materialization "
        "engine is installed: first, second. Source data was committed."
    )


KILLED = """
import sys
from datetime import datetime
from http.client import HTTPConnection
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from test_fetch import _dial
from constellation_insights.collection import fetch, pipeline

def connect(host, timeout):
    connection = HTTPConnection(host, timeout=timeout)
    connection._create_connection = lambda _, *rest: _dial(int(sys.argv[2]), *rest)
    return connection

fetch.HTTPSConnection = connect
pipeline.ROOT = Path(sys.argv[3])
pipeline.find_spec = lambda _: None
if sys.argv[4].startswith("create"):
    from icechunk import Repository
    create = Repository.create
    def stall(storage):
        repository = create(storage)
        if sys.argv[4].removeprefix("create ") in str(storage):
            print("created", flush=True)
            sys.stdin.read()
        return repository
    Repository.create = stall
if sys.argv[4] == "commit":
    write = pipeline.lake.write
    def stall(*args, **kwargs):
        write(*args, **kwargs)
        print("stored", flush=True)
        sys.stdin.read()
    pipeline.lake.write = stall
pipeline.run_due(pipeline.Event(), "demo")
"""


@pytest.mark.parametrize("stage", ["download", "create demo", "commit", "create _runs"])
def test_a_killed_run_can_be_repeated(feed, tmp_path, stage):
    plain("demo", max_mb_per_day=0.01)
    asked = threading.Event()

    def stall(handler):
        asked.set()
        if stage == "download":
            time.sleep(1)
        return 200, CSV.encode()

    feed.answers["feed.example.gov/demo.csv"] = stall
    command = [sys.executable, "-c", KILLED, str(Path(__file__).parent)]
    command += [str(feed.port), str(pipeline.ROOT), stage]
    pipes = {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE}
    with subprocess.Popen(command, **pipes) as process:
        if stage == "download":
            assert asked.wait(20)
        else:
            assert process.stdout.readline() in (b"stored\n", b"created\n")
        process.send_signal(signal.SIGKILL)
    stored = Lake().info("demo/readings") is not None
    assert stored == (stage in ("commit", "create _runs"))
    # The address is not asked again at once by a process that is restarted.
    assert datetime.fromisoformat(entry()["next"]) > datetime.now(UTC)
    feed.answers["feed.example.gov/demo.csv"] = (200, CSV.encode())
    (result,) = pipeline.run_due(threading.Event(), "demo")
    assert result.state == "ok"
    assert readings() == [("GOES-19", 1), ("GOES-18", 2)]
    attempts = Lake().read("_runs/attempts").sortby("time")
    killed = [] if stage == "create _runs" else ["failed"]
    before = ["ok"] if stage == "create _runs" else []
    assert attempts["state"].values.tolist() == [*before, *killed, "ok"]


# Files from a bucket, read by an adapter in its own environment


FILES = """
[[request]]
format = "file"
bucket = "bucket"
prefix = "GLM/{day:%Y/%j}/{hour:%H}/"
names = "goes_r"
set = { platform = "GOES-19", instrument = "GLM", product = "GLM" }
"""
DECODE = """
    value = float(path.read_text())
    time = np.datetime64(meta["start"].replace(tzinfo=None), "us")
    return {"readings": {"time": np.array([time]), "value": np.array([value])}}
"""


def glm(start, body=b"1", issue=0):
    """One 20 s file published a few seconds after it ends."""
    end = start + timedelta(seconds=20)
    made = end + timedelta(seconds=2 + issue)
    key = (
        f"GLM/{start:%Y/%j/%H}/OR_GLM_G19_s{start:%Y%j%H%M%S}0"
        f"_e{end:%Y%j%H%M%S}0_c{made:%Y%j%H%M%S}0.nc"
    )
    return key, (body, made + timedelta(seconds=5))


def starts():
    times = Lake().read("demo/granules")["time"].values
    return [str(t.astype("datetime64[m]"))[11:] for t in times]


def test_files_are_read_once_and_recorded(feed):
    declare("demo", FILES, SAMPLED, GRANULES, adapter=DECODE)
    objects = dict(glm(NOW - timedelta(minutes=m), b"%d" % m) for m in (1, 2, 3))
    feed.bucket("bucket", objects)
    first = pipeline.run_once("demo", now=NOW)
    assert (first.state, first.error, first.added) == ("ok", None, 6)
    assert readings() == [("GOES-19", 3), ("GOES-19", 2), ("GOES-19", 1)]
    ledger = Lake().read("demo/granules")
    assert set(ledger["object"].values) == objects.keys()
    assert ledger["latency_s"].values.tolist() == [7, 7, 7]
    assert ledger["bytes"].values.tolist() == [1, 1, 1]
    assert set(ledger["instrument"].values) == {"GLM"}

    downloads = len(feed.asked)
    objects |= dict([glm(NOW - timedelta(minutes=2), b"9", issue=60)])
    feed.bucket("bucket", objects)
    second = pipeline.run_once("demo", now=NOW + timedelta(minutes=1))
    asked = [path for _, path, _ in feed.asked[downloads:] if "?" not in path]
    assert len(asked) == 1, "only the file that was issued again"
    assert (second.added, second.revised) == (1, 1)
    assert readings()[1] == ("GOES-19", 9)


def test_repair_finds_late_and_replaced_granules_without_replaying_good_ones(feed):
    declare("demo", FILES, SAMPLED, GRANULES, adapter=DECODE)
    start = NOW - timedelta(minutes=12)
    objects = dict([glm(start), glm(start + timedelta(minutes=1))])
    feed.bucket("bucket", objects)
    assert pipeline.run_once("demo", now=NOW).added == 4
    due = entry()["next"]
    changed, (_, published) = glm(start)
    objects[changed] = (b"2", published + timedelta(hours=1))
    objects.update([glm(start + timedelta(minutes=2), b"3")])
    feed.bucket("bucket", objects)
    before = len(feed.asked)
    result = pipeline.repair("demo", NOW, hours=1)
    assert (result.state, result.added, result.revised) == ("ok", 2, 2)
    assert readings() == [("GOES-19", 2), ("GOES-19", 1), ("GOES-19", 3)]
    assert len([p for _, p, _ in feed.asked[before:] if "?" not in p]) == 2
    assert entry()["next"] == due
    assert not pipeline.repair("demo", NOW, hours=1).changed


def test_rolling_repair_ignores_stale_validator_and_preserves_other_rows(feed):
    plain("demo")
    url = "feed.example.gov/demo.csv"
    feed.answers[url] = (200, CSV.encode(), {"ETag": "a"})
    assert pipeline.run_once("demo", now=NOW).added == 2
    feed.answers[url] = (200, b"time,platform,value\n2026-12-16T12:00:00Z,G19,4\n")
    result = pipeline.repair("demo", NOW)
    assert result.revised == 1
    assert "If-None-Match" not in feed.asked[-1][2]
    assert readings() == [("GOES-19", 4), ("GOES-18", 2)]


def test_remote_poll_and_repair_share_durable_state_across_workers(feed, monkeypatch):
    import icechunk as ic

    from constellation_insights.storage import polaris

    repos = {}

    def remote(name, *, create=False, write=False):
        if create and name not in repos:
            repos[name] = ic.Repository.create(ic.in_memory_storage())
        return repos.get(name)

    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORAGE", "polaris")
    monkeypatch.setattr(polaris, "repository", remote)
    plain("demo")
    feed.answers["feed.example.gov/demo.csv"] = (200, CSV.encode())
    assert pipeline.run_due(threading.Event())[0].added == 2
    pinned = Lake()
    assert pinned.info("demo/readings").rows == 2
    assert pipeline.run_due(threading.Event()) == []
    feed.answers["feed.example.gov/demo.csv"] = (
        200,
        CSV.replace("G18,2", "G18,5").encode(),
    )
    assert pipeline.repair("demo", NOW).revised == 1
    assert readings()[-1] == ("GOES-18", 5)
    assert pinned.read("demo/readings").value.values.tolist() == [1, 2]
    assert set(repos) == {"source_demo", "state", "runs"}
    assert Lake().info("_runs/attempts").rows == 2
    assert entry()["bytes_today"] == 2 * len(CSV)
    assert not feed.lake.exists()


def test_a_damaged_file_does_not_hold_up_the_others(feed):
    declare("demo", FILES, SAMPLED, GRANULES, adapter=DECODE)
    good, bad = glm(NOW - timedelta(minutes=1)), glm(NOW - timedelta(minutes=2), b"?")
    feed.bucket("bucket", dict([good, bad]))
    result = pipeline.run_once("demo", now=NOW)
    assert (result.state, result.quarantined) == ("ok", 1)
    assert bad[0] in result.rejects[0]["example"]
    assert "adapter.py line" in result.rejects[0]["example"]
    assert starts() == ["12:29"], "the damaged file stays unread and is tried again"
    feed.bucket("bucket", dict([bad]))
    shutil.rmtree(Lake().path)
    result = pipeline.run_once("demo", now=NOW)
    assert result.state == "failed"
    assert "could not convert string to float" in result.error


FRAGILE = """
    import os, time
    if path.read_text() == "crash":
        os.abort()
    if path.read_text() == "hang":
        time.sleep(60)
""" + DECODE.lstrip("\n")


@pytest.mark.parametrize("how", ["crash", "hang"])
def test_a_file_that_ends_the_decoder_costs_only_itself(feed, how):
    declare("demo", FILES, SAMPLED, GRANULES, adapter=FRAGILE, timeout="3s")
    files = [glm(NOW - timedelta(minutes=m)) for m in (1, 2, 4)]
    bad = glm(NOW - timedelta(minutes=3), how.encode())
    feed.bucket("bucket", dict([*files, bad]))
    result = pipeline.run_once("demo", now=NOW)
    assert (result.state, result.quarantined) == ("ok", 1), result.error
    assert starts() == ["12:26", "12:28", "12:29"]
    example = result.rejects[0]["example"]
    assert bad[0] in example
    assert ("took longer than" if how == "hang" else "exit status 134") in example


def asked_for(feed, key):
    return sum(path == f"/{key}" for _, path, _ in feed.asked)


def test_a_bad_file_is_left_alone_after_a_few_tries(feed):
    declare("demo", FILES, SAMPLED, GRANULES, adapter=FRAGILE)
    bad = glm(NOW - timedelta(minutes=1), b"crash")
    feed.bucket("bucket", dict([bad]))
    states = [pipeline.run_once("demo", now=NOW).state for _ in range(5)]
    # It may mean that the format changed, so a new bad file is a failure at first.
    assert states == ["failed", "ok", "ok", "ok", "ok"]
    assert asked_for(feed, bad[0]) == pipeline.TRIES


def test_a_broken_adapter_does_not_wait_for_every_file(feed):
    declare("demo", FILES, SAMPLED, GRANULES, adapter=FRAGILE)
    minutes = range(1, 8)
    files = [glm(NOW - timedelta(minutes=m), b"crash") for m in minutes]
    feed.bucket("bucket", dict(files))
    result = pipeline.run_once("demo", now=NOW)
    assert result.state == "failed" and "exit status 134" in result.error
    assert len(entry()["unreadable"]) == adapter_host.CRASHES


def test_a_file_that_is_listed_but_gone_is_set_aside(feed):
    declare("demo", FILES, SAMPLED, GRANULES, adapter=DECODE)
    good, gone = glm(NOW - timedelta(minutes=1)), glm(NOW - timedelta(minutes=2))
    feed.bucket("bucket", dict([good, gone]))
    feed.answers[f"bucket.s3.amazonaws.com/{gone[0]}"] = (404,)
    result = pipeline.run_once("demo", now=NOW)
    assert (result.state, result.quarantined) == ("ok", 1), result.error
    assert result.rejects[0]["reason"] == "file is listed but missing"
    assert starts() == ["12:29"]


def test_sources_can_start_the_same_environment_at_once(tmp_path, monkeypatch):
    monkeypatch.setattr(adapter_host, "LAUNCHERS", tmp_path / "launchers")
    adapter = tmp_path / "adapter.py"
    together = threading.Barrier(8)

    def launch(_):
        together.wait()
        return adapter_host._launcher(adapter)

    for round in range(20):
        header = f"# /// script\n# dependencies = ['demo{round}']\n# ///\n"
        adapter.write_text(header)
        with ThreadPoolExecutor(8) as pool:
            (launcher,) = set(pool.map(launch, range(8)))
        assert launcher.exists()
    assert len(list((tmp_path / "launchers").iterdir())) == 20


def test_files_that_do_not_fit_wait_for_the_next_run(feed):
    declare("demo", FILES, SAMPLED, GRANULES, adapter=DECODE, max_mb_per_run=0.005)
    body = b"1" + b" " * 1500
    feed.bucket(
        "bucket", dict(glm(NOW - timedelta(minutes=m), body) for m in range(1, 5))
    )
    first = pipeline.run_once("demo", now=NOW)
    assert (first.state, first.waiting) == ("ok", 2), first.error
    assert starts() == ["12:28", "12:29"], "the newest come first"
    while (result := pipeline.run_once("demo", now=NOW)).waiting:
        assert result.state == "ok", result.error
    assert starts() == ["12:26", "12:27", "12:28", "12:29"]


def test_minutes_and_limit_choose_files(feed):
    hours = [NOW - timedelta(minutes=m) for m in range(0, 180, 5)]
    feed.bucket("bucket", dict(glm(start) for start in hours), page=50)
    minutes = FILES + 'minutes = ["45", "05"]\n'
    declare("demo", minutes, SAMPLED, GRANULES, adapter=DECODE)
    assert pipeline.run_once("demo", now=NOW).state == "ok"
    assert starts() == [
        *("09:45", "09:50", "09:55", "10:00"),
        *("10:45", "10:50", "10:55", "11:00"),
        *("11:45", "11:50", "11:55", "12:00"),
    ]
    shutil.rmtree(Lake().path)
    limited = FILES + 'limit = { count = 1, per = "1h" }\n'
    declare("demo", limited, SAMPLED, GRANULES, adapter=DECODE)
    pipeline.run_once("demo", now=NOW)
    chosen = starts()
    assert chosen == ["09:35", "10:00", "11:00", "12:00"]
    later = pipeline.run_once("demo", now=NOW + timedelta(minutes=5))
    assert (later.added, starts()) == (0, chosen)


def test_a_listing_records_files_without_downloading_them(feed):
    listing = FILES.replace('"file"', '"listing"\ndataset = "granules"')
    declare("demo", listing, GRANULES)
    objects = dict(glm(NOW - timedelta(minutes=m)) for m in range(1, 8))
    feed.bucket("bucket", objects)
    result = pipeline.run_once("demo", now=NOW)
    assert (result.state, result.added) == ("ok", 7)
    assert all("list-type" in path for _, path, _ in feed.asked)
    again = len(feed.asked)
    assert pipeline.run_once("demo", now=NOW).added == 0
    assert "start-after" in feed.asked[again + 3][1]


def test_twin_buckets_are_each_listed_from_where_they_were_left(feed):
    listing = FILES.replace('"file"', '"listing"\ndataset = "granules"')
    twin = listing.replace('"bucket"', '"twin"').replace('"GOES-19"', '"GOES-18"')
    hosts = ["bucket.s3.amazonaws.com", "twin.s3.amazonaws.com"]
    declare("demo", listing, twin, GRANULES, hosts=hosts)
    key, file = glm(NOW - timedelta(minutes=5))
    feed.bucket("bucket", {key: file})
    feed.bucket("twin", {key.replace("_G19_", "_G18_"): file})
    assert pipeline.run_once("demo", now=NOW).added == 2
    again = len(feed.asked)
    assert pipeline.run_once("demo", now=NOW).added == 0
    resumed = {host for host, path, _ in feed.asked[again:] if "start-after" in path}
    assert resumed == set(hosts)


def test_an_adapter_gets_no_credentials_and_no_network(feed, monkeypatch):
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "GITHUB_TOKEN"):
        monkeypatch.setenv(name, "example")
    notes = SAMPLED.replace('"readings"', '"notes"').replace(
        'value = { units = "1" }', "text = {}"
    )
    notes = notes.replace('primary = "value"', 'primary = "text"')
    declare(
        "demo",
        FILES,
        notes,
        GRANULES,
        adapter="""
    import os
    socket = __import__("socket")  # the validator only sees plain imports
    try:
        socket.create_connection(("127.0.0.1", 9), timeout=1)
        reached = "connected"
    except PermissionError as exc:
        reached = str(exc)
    home = os.listdir(os.environ["HOME"])
    facts = {"names": sorted(os.environ), "reached": reached, "home": home,
             "offline": os.environ["UV_OFFLINE"]}
    time = np.datetime64(meta["start"].replace(tzinfo=None), "us")
    return {"notes": {"time": np.array([time]), "text": np.array([json.dumps(facts)])}}
""",
    )
    feed.bucket("bucket", dict([glm(NOW - timedelta(minutes=1))]))
    result = pipeline.run_once("demo", now=NOW)
    assert result.state == "ok", result.error
    facts = json.loads(str(Lake().read("demo/notes")["text"].values[0]))
    assert not [n for n in facts["names"] if n.startswith(("AWS", "GITHUB"))]
    assert facts["offline"] == "1"
    assert facts["home"] == []
    assert "cannot open connections" in facts["reached"]


def test_an_adapter_that_imports_a_network_module_fails_validation(feed):
    declare(
        "demo", FILES, SAMPLED, GRANULES, adapter="    import socket\n    return {}\n"
    )
    problems = [str(problem) for problem in validate.run(pipeline.ROOT)]
    assert any("cannot import socket" in problem for problem in problems)


def test_a_source_that_is_not_allowed_never_runs(feed, caplog):
    plain("login", hosts=["feed.example.gov", "data.lpdaac.earthdatacloud.nasa.gov"])
    declare("sly", FILES, SAMPLED, GRANULES, adapter="    import socket\n")
    plain("fine")
    feed.answers["feed.example.gov/fine.csv"] = (200, CSV.encode())
    for id, problem in (("login", "needs a login"), ("sly", "cannot import socket")):
        with pytest.raises(pipeline.SourceError, match=problem):
            pipeline.run_once(id, now=NOW)
        assert (entry(id)["state"], problem in entry(id)["error"]) == ("stopped", True)
    assert [r.source for r in pipeline.run_due(threading.Event())] == ["fine"]
    assert "needs a login" in caplog.text and "cannot import socket" in caplog.text
    assert [path for _, path, _ in feed.asked] == ["/fine.csv"]


def test_an_adapter_can_ask_for_further_files(feed):
    declare(
        "demo",
        """
[[request]]
format = "json"
urls = ["https://feed.example.gov/index.json"]
set = { platform = "GOES-18" }
""",
        READINGS,
        adapter="""
    if meta["set"].get("kind") != "reading":
        return {}
    row = json.loads(path.read_text())
    return {"readings": {"time": np.array([row["time"]], "M8[us]"),
                         "value": np.array([meta["parameters"]["scale"] * row["value"]])}}


def follow(path, meta):
    if meta["set"].get("kind"):
        return []
    return [{"url": url, "set": {"kind": "reading"}} for url in json.loads(path.read_text())]
""",
        parameters={},
    )
    toml = pipeline.ROOT / "sources/demo/source.toml"
    text = toml.read_text().replace("parameters = {}", "parameters = { scale = 2 }")
    toml.write_text(text)
    links = [f"https://feed.example.gov/{i}.json" for i in (1, 2)]
    feed.answers["feed.example.gov/index.json"] = (200, json.dumps(links).encode())
    for i in (1, 2):
        row = {"time": f"2026-12-16T0{i}:00", "value": i}
        feed.answers[f"feed.example.gov/{i}.json"] = (200, json.dumps(row).encode())
    result = pipeline.run_once("demo", now=NOW)
    assert (result.state, result.error) == ("ok", None)
    assert readings() == [("GOES-18", 2), ("GOES-18", 4)]

    links = ["https://elsewhere.example.com/1.json"]
    feed.answers["feed.example.gov/index.json"] = (200, json.dumps(links).encode())
    result = pipeline.run_once("demo", now=NOW)
    assert "elsewhere.example.com" in result.error


def test_an_adapter_sees_the_context_it_declared(feed):
    plain("other")
    feed.answers["feed.example.gov/other.csv"] = (200, CSV.encode())
    pipeline.run_once("other", now=NOW)
    declare(
        "demo",
        FILES,
        SAMPLED,
        GRANULES,
        adapter="""
    other = meta["context"]["other/readings"]
    assert other["platform"].tolist() == ["GOES-19", "GOES-18"]
    assert meta["context"]["other/nothing"] == {}
    return {"readings": {"time": other["time"][:1], "value": other["value"][:1] + 10}}
""",
        context=["other/readings", "other/nothing"],
    )
    feed.bucket("bucket", dict([glm(NOW - timedelta(minutes=1))]))
    result = pipeline.run_once("demo", now=NOW)
    assert (result.state, result.error) == ("ok", None)
    assert readings() == [("GOES-19", 11)]


def test_missing_readings_survive_the_way_back_from_an_adapter(feed):
    declare(
        "demo",
        FILES,
        SAMPLED + 'note = { type = "string" }\n',
        GRANULES,
        adapter="""
    start = np.datetime64(meta["start"].replace(tzinfo=None), "us")
    value = np.ma.masked_equal(np.array([7, -999], "i2"), -999)
    return {"readings": {"time": start + np.arange(2), "value": value,
                         "note": np.array(["a", None], object)}}
""",
    )
    feed.bucket("bucket", dict([glm(NOW - timedelta(minutes=1))]))
    result = pipeline.run_once("demo", now=NOW)
    assert (result.state, result.error) == ("ok", None)
    rows = Lake().read("demo/readings")
    assert str(rows["value"].values.tolist()) == "[7.0, nan]"
    assert rows["note"].values.tolist() == ["a", ""]


def test_a_hanging_adapter_is_stopped(feed):
    declare(
        "demo",
        FILES,
        SAMPLED,
        GRANULES,
        adapter="    import time\n    time.sleep(60)\n    return {}\n",
        timeout="3s",
    )
    feed.bucket("bucket", dict([glm(NOW - timedelta(minutes=1))]))
    started = time.monotonic()
    result = pipeline.run_once("demo", now=NOW)
    assert (result.state, "took longer than" in result.error) == ("failed", True)
    assert time.monotonic() - started < 20


# The schedule


def test_a_dataset_that_loses_all_its_rows_is_a_warning(feed):
    plain("demo")
    payload = CSV.replace("G19", "Himawari-9").replace("G18", "Himawari-9")
    feed.answers["feed.example.gov/demo.csv"] = (200, payload.encode())
    result = pipeline.run_once("demo", now=NOW)
    assert (result.state, result.quarantined) == ("ok", 2)
    assert result.warnings == ("none of the rows of demo/readings could be used",)
    assert entry()["warnings"] == list(result.warnings)


def test_a_changed_declaration_reads_an_unchanged_file_again(feed):
    def conditional(handler):
        if handler.headers["If-None-Match"] == '"1"':
            return 304, b"", {"Content-Length": 0}
        return 200, CSV.encode(), {"ETag": '"1"'}

    feed.answers["feed.example.gov/demo.csv"] = conditional
    where = 'where = [["value", ">", 1]]\n[dataset.columns]'
    declare("demo", REQUEST, READINGS.replace("[dataset.columns]", where))
    pipeline.run_once("demo", now=NOW)
    assert readings() == [("GOES-18", 2)]
    plain("demo")
    assert pipeline.run_once("demo", now=NOW).added == 1
    assert pipeline.run_once("demo", now=NOW).requests[0][1] == 304


def test_the_loop_survives_a_history_it_cannot_store(feed, monkeypatch, caplog):
    write, refused = pipeline.lake.write, threading.Event()

    def full(owner, *args, **kwargs):
        if owner == "_runs":
            refused.set()
            raise OSError("no space left on device")
        return write(owner, *args, **kwargs)

    monkeypatch.setattr(pipeline.lake, "write", full)
    monkeypatch.setattr(pipeline, "TICK", 0.02)
    monkeypatch.setattr(pipeline, "FLUSH", timedelta(0))
    plain("demo", every="1s")
    feed.answers["feed.example.gov/demo.csv"] = (200, CSV.encode())
    stop = threading.Event()
    loop = threading.Thread(target=pipeline.loop, args=(stop,))
    loop.start()
    assert refused.wait(10)
    asked = len(feed.asked)
    deadline = time.monotonic() + 10
    while len(feed.asked) <= asked and time.monotonic() < deadline:
        time.sleep(0.05)
    stop.set()
    loop.join(10)
    assert len(feed.asked) > asked, "it goes on collecting"
    assert "no space left on device" in caplog.text
    monkeypatch.setattr(pipeline.lake, "write", write)
    pipeline.run_due(threading.Event())
    assert Lake().read("_runs/attempts").sizes["obs"] >= len(feed.asked) - 1


def test_the_history_follows_a_change_of_its_columns(feed, monkeypatch):
    plain("demo")
    feed.answers["feed.example.gov/demo.csv"] = (200, CSV.encode())
    now = pipeline.ATTEMPTS
    columns = {name: c for name, c in now.columns.items() if name != "removed"}
    old = replace(now, columns=columns | {"gone": Column(const="x")})
    monkeypatch.setattr(pipeline, "ATTEMPTS", old)
    names = tuple(name for name in pipeline._PENDING if name != "removed")
    monkeypatch.setattr(pipeline, "_PENDING", names)
    pipeline.run_due(threading.Event(), "demo")
    monkeypatch.undo()
    monkeypatch.setattr(pipeline, "ROOT", feed.root)
    monkeypatch.setattr(fetch, "HTTPSConnection", feed.connect)
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_LAKE", str(feed.lake))
    pipeline.run_due(threading.Event(), "demo")
    attempts = Lake().read("_runs/attempts").sortby("time")
    assert attempts["added"].values.tolist() == [2, 0]
    assert attempts["removed"].values.tolist() == [0, 0]
    assert "gone" not in attempts


def test_folders_of_killed_runs_are_removed(feed, monkeypatch, tmp_path):
    monkeypatch.setattr(pipeline, "gettempdir", lambda: str(tmp_path))
    with subprocess.Popen([sys.executable, "-c", ""]) as gone:
        pass
    names = [f"orbital-{gone.pid}-a", f"orbital-{os.getpid()}-b", "orbital-old"]
    for name in names:
        (tmp_path / name).mkdir()
    pipeline.run_due(threading.Event())
    assert [(tmp_path / name).exists() for name in names] == [False, True, True]


def test_a_backfill_waits_for_the_run_under_way(feed):
    declare("demo", REQUEST.replace("{id}.csv", "past.csv?from={since}"), READINGS)
    feed.answers["feed.example.gov/past.csv"] = (200, CSV.encode())
    start = datetime(2026, 12, 10, tzinfo=UTC)
    with ThreadPoolExecutor(1) as pool:
        with pipeline._lock("demo.run"):
            past = pool.submit(
                lambda: list(pipeline.backfill("demo", start, start + pipeline.DAY))
            )
            time.sleep(0.3)
            assert not past.done()
        assert [r.state for r in past.result(20)] == ["ok"]


def test_a_backfill_that_stops_early_is_a_failure(feed, monkeypatch):
    request = REQUEST.replace("{id}.csv", "past.csv?from={since}")
    declare("demo", request, READINGS, max_mb_per_day=0.0001)
    feed.answers["feed.example.gov/past.csv"] = (200, CSV.encode())
    days = ["--start", "2026-12-10T00:00Z", "--end", "2026-12-12T00:00Z"]
    command = [
        "constellation-insights",
        "pipeline",
        "backfill",
        "--source",
        "demo",
        *days,
    ]
    monkeypatch.setattr(sys, "argv", command)
    with pytest.raises(SystemExit) as stopped:
        cli.main()
    assert stopped.value.code == 1


def test_backfill_asks_for_each_day(feed):
    dated = REQUEST.replace("{id}.csv", "past.csv?from={since}&to={until}")
    declare("demo", REQUEST, dated, READINGS)
    feed.answers["feed.example.gov/past.csv"] = (200, CSV.encode())
    start = datetime(2026, 12, 10, tzinfo=UTC)
    results = list(pipeline.backfill("demo", start, start + timedelta(days=1.5)))
    assert [r.state for r in results] == ["ok", "ok"]
    assert [path for _, path, _ in feed.asked] == [
        "/past.csv?from=2026-12-10T00:00:00Z&to=2026-12-11T00:00:00Z",
        "/past.csv?from=2026-12-11T00:00:00Z&to=2026-12-11T12:00:00Z",
    ]
    assert entry()["state"] == "never", "the schedule is not affected"
    plain("demo")
    with pytest.raises(pipeline.SourceError, match="only offers current data"):
        next(pipeline.backfill("demo", start, start + timedelta(days=1)))


class Waits(threading.Event):
    """Records each wait instead of waiting. Stops at the one numbered `last`."""

    def __init__(self, last=None):
        super().__init__()
        self.asked, self.last = [], last

    def wait(self, timeout=None):
        self.asked.append(timeout)
        return len(self.asked) == self.last


def test_a_backfill_pauses_between_days_and_retries_a_failed_one(feed, monkeypatch):
    monkeypatch.setattr(pipeline, "PAUSE", 20)
    monkeypatch.setattr(pipeline, "RETRIES", (60, 180))
    declare("demo", REQUEST.replace("{id}.csv", "past.csv?from={since}"), READINGS)
    start = datetime(2026, 12, 10, tzinfo=UTC)
    period = (start, start + 2 * pipeline.DAY)

    feed.answers["feed.example.gov/past.csv"] = (200, CSV.encode())
    stop = Waits()
    assert [r.state for r in pipeline.backfill("demo", *period, stop)] == ["ok", "ok"]
    assert stop.asked == [20], "no pause after the last day"

    stop = Waits(last=1)
    assert len(list(pipeline.backfill("demo", *period, stop))) == 1

    feed.answers["feed.example.gov/past.csv"] = (200, b"not,the,columns")
    stop = Waits()
    results = list(pipeline.backfill("demo", *period, stop))
    assert [r.state for r in results] == ["failed"]
    assert stop.asked == [60, 180]

    feed.answers["feed.example.gov/past.csv"] = (403, b"")
    stop = Waits()
    results = list(pipeline.backfill("demo", *period, stop))
    assert [r.state for r in results] == ["blocked"]
    assert stop.asked == [], "a refusal is never asked again"


def test_the_loop_collects_until_told_to_stop(feed, monkeypatch):
    monkeypatch.setattr(pipeline, "TICK", 0.02)
    plain("demo", every="1s")
    plain("slow")
    feed.answers["feed.example.gov/demo.csv"] = (200, CSV.encode())
    asked = threading.Event()

    def slow(handler):
        asked.set()
        time.sleep(0.5)
        return 200, CSV.encode()

    feed.answers["feed.example.gov/slow.csv"] = slow
    stop = threading.Event()
    loop = threading.Thread(target=pipeline.loop, args=(stop,))
    loop.start()
    assert asked.wait(10)
    stop.set()
    loop.join(10)
    assert not loop.is_alive()
    assert len(readings("slow")) == 2, "a run under way is finished"
    attempts = Lake().read("_runs/attempts")
    assert set(attempts["source"].values) == {"demo", "slow"}


def test_the_command_stops_on_sigterm(tmp_path):
    environment = os.environ | {"CONSTELLATION_INSIGHTS_LAKE": str(tmp_path / "lake")}
    code = "from constellation_insights.cli import legacy as cli; from constellation_insights.collection import pipeline; from pathlib import Path; "
    code += f"pipeline.ROOT = Path({str(tmp_path)!r}); cli.main()"
    command = [sys.executable, "-c", code, "pipeline", "run"]
    with subprocess.Popen(command, env=environment) as process:
        status = tmp_path / "lake/status.json"
        for _ in range(200):
            if status.exists():
                break
            time.sleep(0.1)
        process.terminate()
        assert process.wait(10) == 0


def test_the_plan_never_exceeds_the_daily_cap(feed):
    plain("demo")
    plain("rare", every="1d")
    plans = {row["source"]: row["max_mb_per_day"] for row in pipeline.plan()}
    assert plans == {"demo": 1, "rare": 0.01}
    assert feed.asked == []


def test_gc_drops_rows_past_keep(feed):
    plain("demo")
    feed.answers["feed.example.gov/demo.csv"] = (200, CSV.encode())
    pipeline.run_once("demo", now=NOW)
    pipeline._flush(NOW)
    results = pipeline.gc(NOW + timedelta(days=40))
    assert results["demo"]["dropped"] == ["demo/readings/2026-12-16"]
    assert results["_runs"]["dropped"] == []


def test_a_broken_declaration_is_explained(feed):
    plain("demo", access="paid")
    with pytest.raises(pipeline.SourceError, match=r"sources/demo/source.toml: access"):
        pipeline.run_once("demo")
    with pytest.raises(pipeline.SourceError, match="no sources/nothing/source.toml"):
        pipeline.run_once("nothing")
