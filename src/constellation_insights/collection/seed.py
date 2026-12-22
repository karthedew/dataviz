"""Fill a gap in the lake with the samples of the first collectors.

The live feeds only offer their newest hours or days. After the first start, or after
the computer was off for days, part of the week on the pages would stay empty. The
scripts in scripts/observations still take thinned samples of a whole past week, which
go into datasets of their own with origin = "import".
"""

import json
import logging
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from ..config.catalog import ROOT
from ..config.declare import load
from ..publishing.jobs import cutoff
from ..storage import lake
from ..storage.contract import build
from ..storage.store import SAMPLES

log = logging.getLogger(__name__)

SCRIPTS = ROOT / "scripts/observations"
TIMEOUT = timedelta(minutes=15)
# Where each file goes, and how close to a stored reading a new one may come. Two
# seedings take their samples at different hours. Adding the second to a week that is
# already filled would double it, so only readings that stand apart count as new.
# None marks files that hold every reading, which the key alone keeps apart.
TARGETS = {
    "noaa_glm/weekly_sample": ("samples/lightning.json", timedelta(hours=2)),
    "noaa_glm/storm_cases": ("storms.json", None),
    "nasa_firms/detections_thinned": ("samples/fire.json", timedelta(hours=1)),
    "nasa_firms/summit_pixels": ("volcano_events.json", None),
    "noaa_swpc/xrs_15m": ("samples/space_weather.json", timedelta(minutes=15)),
    "iem_metar/reports_3h": ("samples/weather.json", timedelta(minutes=90)),
}


def seed(folder: Path | None = None, end: datetime | None = None) -> dict:
    """Add one past week to the lake and say what each dataset gained.

    Without `folder`, the week ending at `end` or at the last whole hour is collected
    first. A folder has the layout of data/. A missing file leaves the others alone.
    """
    if folder is not None:
        return _store(Path(folder))
    with TemporaryDirectory(prefix="orbital-seed-") as work:
        collect(Path(work), cutoff(end))
        return _store(Path(work))


def collect(folder: Path, end: datetime) -> None:
    """Run the old collectors one by one, so that one closed feed costs one sample."""
    stamp, firms = end.isoformat(), folder / "firms.csv"
    notices = folder / "volcanoes.json"

    def run(script, *args):
        command = ["uv", "run", "--script", SCRIPTS / script, *args]
        try:
            subprocess.run(
                command,
                check=True,
                cwd=ROOT,
                stdout=sys.stderr,
                timeout=TIMEOUT.total_seconds(),
            )
        except subprocess.CalledProcessError, subprocess.TimeoutExpired:
            log.exception("%s failed, its samples are left out", script)

    for name in ("weather", "lightning", "fire", "space_weather"):
        saved = ("--save-firms", firms) if name == "fire" else ()
        run("refresh.py", "--only", name, "--end", stamp, "--output", folder, *saved)
    run("volcanoes.py", "--end", stamp, "--output", notices)
    if firms.exists() and notices.exists():
        run(
            "volcano_events.py",
            *("--catalog", notices, "--firms-csv", firms),
            *("--output", folder / "volcano_events.json"),
        )
    # Four fixed hours of 15 December 2026, so there is nothing to collect again.
    shutil.copyfile(SAMPLES / "storms.json", folder / "storms.json")


def _store(folder: Path) -> dict:
    sources = load(ROOT)[0].sources
    run = f"seed-{datetime.now(UTC):%Y%m%dT%H%M%S}"
    results = {}
    for id, (name, apart) in TARGETS.items():
        path = folder / name
        if not path.is_file():
            results[id] = {"missing": name}
            continue
        owner, short = id.split("/")
        decls = sources[owner].datasets
        records = _records(short, json.loads(path.read_bytes()))
        columns = _columns(short, records)
        stored, rejects = build(decls[short], columns)
        new = _apart(id, stored["time"], apart)
        batch = {name: values[new] for name, values in stored.items()}
        written = lake.write(owner, {short: batch}, decls, meta={"run": run})
        results[id] = {
            "read": len(records),
            "added": written.added,
            "revised": written.revised,
            "rejected": {reject.reason: reject.rows for reject in rejects},
        }
    return results


def _records(short: str, doc: dict) -> list[dict]:
    if short == "summit_pixels":
        doc = doc["fire"]
    return doc["records"]


def _columns(short: str, records: list[dict]) -> dict[str, np.ndarray]:
    """The records under the names and units that the source declares."""

    def column(name, dtype=object):
        return np.array([row[name] for row in records], dtype=dtype)

    time, value = column("time"), column("value", float)
    place = {name: column(name, float) for name in ("lat", "lon")}
    if short == "reports_3h":
        return {
            "time": time,
            **place,
            "station": column("label"),
            "temperature": value,
        }
    columns = {"time": time, "platform": column("platform")}
    if short == "xrs_15m":
        # The old files are in microwatts.
        return columns | {"flux": value * 1e-6}
    # What the label adds is "NOAA-20 VIIRS · high confidence" or "GOES-19 GLM · 871".
    detail = [row["label"].rpartition(" · ")[2] for row in records]
    if short in ("detections_thinned", "summit_pixels"):
        words = [text.removesuffix(" confidence") for text in detail]
        return columns | place | {"frp": value, "confidence": np.array(words, object)}
    columns |= place | {"energy": value, "flash": np.array(detail, dtype="int64")}
    if short == "storm_cases":
        columns["storm"] = column("storm")
    return columns


def _apart(id: str, times: np.ndarray, apart: timedelta | None) -> np.ndarray:
    """Which readings are further than `apart` from everything already stored."""
    everything = np.ones(len(times), dtype=bool)
    if apart is None or not lake.Lake().info(id):
        return everything
    held = lake.Lake().read(id, columns=["time"])["time"].values
    if not len(held):
        return everything
    held = held.astype("datetime64[us]").astype("int64")
    after = np.searchsorted(held, times)
    near = np.minimum(
        np.abs(times - held[np.minimum(after, len(held) - 1)]),
        np.abs(times - held[np.maximum(after - 1, 0)]),
    )
    return near > apart / timedelta(microseconds=1)
