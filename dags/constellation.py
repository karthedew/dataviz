"""Airflow 3 jobs for Constellation Insights. See docs/airflow.md.

The lakehouse scheduler runs Python 3.13; launch the locked Python 3.14
application only inside tasks. Never pass observations or credentials in XCom.
"""

import json
import os
import runpy
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

from airflow.sdk import Param, dag, task

OPTIONS = {
    "start_date": datetime(2026, 1, 1, tzinfo=UTC),
    "catchup": False,
    "max_active_runs": 1,
    "tags": ["constellation", "polaris", "rustfs", "icechunk"],
    # One slot shared across DAGs. Collection itself parallelizes the sources.
    "default_args": {
        "pool": "constellation_writer",
        "execution_timeout": timedelta(hours=2),
    },
}


def _run(*args, capture=False):
    root = Path(
        os.getenv("CONSTELLATION_INSIGHTS_ROOT", Path(__file__).resolve().parents[1])
    )
    cache = Path.home() / ".cache/constellation"
    env = os.environ | {
        "CONSTELLATION_INSIGHTS_STORAGE": "polaris",
        "CONSTELLATION_INSIGHTS_WORKLOAD": "writer",
        "CONSTELLATION_INSIGHTS_ADAPTERS": str(cache / "adapters"),
        "UV_PROJECT_ENVIRONMENT": str(cache / "venv"),
    }
    catalog = root / "catalog.json"
    if catalog.is_file():
        env["CONSTELLATION_INSIGHTS_CATALOG"] = str(catalog)
        document = json.loads(catalog.read_text())
        if "writer_connection" in document:
            # Resolve only in a running task. Other DAGs keep their own settings.
            writer = runpy.run_path(str(root / "scripts/airflow_writer.py"))
            env.update(writer["task_environment"](document))
    env.pop("VIRTUAL_ENV", None)
    result = subprocess.run(
        ["uv", "run", "--locked", "--no-dev", "constellation-insights", *args],
        check=True,
        cwd=root,
        env=env,
        text=True,
        stdout=subprocess.PIPE if capture else None,
    )
    if capture:
        return json.loads(result.stdout)


@dag(schedule="*/5 * * * *", **OPTIONS)
def constellation_poll():
    @task(priority_weight=10)
    def collect_due():
        # The pipeline owns per-source next-attempt times, caps and backoff.
        _run("pipeline", "run", "--once", "--no-publish")

    collect_due()


@dag(
    schedule="8 * * * *",
    params={"end": Param(None, type=["null", "string"])},
    **OPTIONS,
)
def constellation_publish():
    @task(priority_weight=5, retries=1, retry_delay=timedelta(minutes=5))
    def publish_week(params):
        # An explicit older cutoff publishes a separate week branch.
        end = params["end"]
        _run("publish", *(["--end", end] if end else []))

    publish_week()


@dag(
    schedule=None,
    params={
        "source": Param(type="string", pattern="^[a-z][a-z0-9_]*$"),
        "start": Param(type="string", format="date-time"),
        "end": Param(type="string", format="date-time"),
    },
    **OPTIONS,
)
def constellation_backfill():
    @task
    def windows(params):
        start, end = (
            datetime.fromisoformat(params[key]).astimezone(UTC)
            for key in ("start", "end")
        )
        if not start < end <= datetime.now(UTC) or end - start > timedelta(days=31):
            raise ValueError("Choose up to 31 past days, with start before end")
        # Each day can be retried independently and releases the writer slot
        # for higher-priority live polling between days.
        periods = []
        while start < end:
            until = min(start + timedelta(days=1), end)
            periods.append([start.isoformat(), until.isoformat()])
            start = until
        return periods

    @task
    def fill(period, params):
        _run(
            "pipeline",
            "backfill",
            "--source",
            params["source"],
            "--start",
            period[0],
            "--end",
            period[1],
        )

    fill.expand(period=windows())


@dag(
    schedule="17 */6 * * *",
    params={
        "source": Param(None, type=["null", "string"], pattern="^[a-z][a-z0-9_]*$"),
        "hours": Param(6, type="integer", minimum=1, maximum=24),
        "lag_hours": Param(24, type="integer", minimum=0),
    },
    **OPTIONS,
)
def constellation_repair():
    @task
    def sources(params):
        if params["source"]:
            return [params["source"]]
        return [
            row["source"]
            for row in _run("pipeline", "plan", capture=True)
            if row["dated"]
        ]

    # A missing six-hour stretch of GLM can take several capped downloads.
    # Release the writer between passes and retry against the committed ledger.
    @task(retries=4, retry_delay=timedelta(minutes=1))
    def recheck(source, params, dag_run):
        # Anchor to the scheduled run, including on retry and manual clears.
        at = dag_run.run_after.astimezone(UTC).replace(
            minute=0, second=0, microsecond=0
        )
        end = at - timedelta(hours=params["lag_hours"])
        _run(
            "pipeline",
            "repair",
            "--source",
            source,
            "--end",
            end.isoformat(),
            "--hours",
            str(params["hours"]),
        )

    recheck.expand(source=sources())


@dag(schedule=None, **OPTIONS)
def constellation_seed():
    @task
    def sample_week():
        _run("pipeline", "seed")

    sample_week()


@dag(
    schedule="43 4 * * *",
    params={"dry_run": Param(False, type="boolean")},
    **OPTIONS,
)
def constellation_maintenance():
    @task
    def enforce_retention(params):
        # Preview every repository before changing any, holding the single
        # writer slot throughout. A failed preview stops this task.
        _run("pipeline", "gc", "--dry-run")
        if not params["dry_run"]:
            _run("pipeline", "gc")

    enforce_retention()


poll = constellation_poll()
publish = constellation_publish()
backfill = constellation_backfill()
repair = constellation_repair()
seed = constellation_seed()
maintenance = constellation_maintenance()
