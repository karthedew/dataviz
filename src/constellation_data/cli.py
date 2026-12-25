"""Collect, publish and check data. ``ci app`` shows it."""

import argparse
import json
import logging
import signal
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from threading import Event

import uvicorn

from constellation_insights.config.catalog import PAGES, ROOT
from constellation_insights.config.registry import REGISTRY, load_registry

from .publishing.products import ALGORITHMS, load_algorithms
from .storage.store import SAMPLES, Atlas, ingest


def moment(text: str) -> datetime:
    """Read a command-line time, in UTC unless it says otherwise."""
    value = datetime.fromisoformat(text)
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def add_pipeline(commands):
    pipeline = commands.add_parser("pipeline", help="Collect the declared sources")
    tasks = pipeline.add_subparsers(dest="task", required=True)
    run = tasks.add_parser("run", help="Collect continuously until interrupted")
    run.add_argument(
        "--once", action="store_true", help="Collect what is due, then exit"
    )
    run.add_argument("--source", help="With --once, collect this source now")
    run.add_argument(
        "--no-publish",
        action="store_true",
        help="Only collect. Otherwise the pages get the new week once an hour",
    )
    tasks.add_parser("plan", help="Show the declared MB per day, without network")
    tasks.add_parser("status", help="Show the last attempt of every source")
    past = tasks.add_parser("backfill", help="Collect a past period of one source")
    past.add_argument("--source", required=True)
    past.add_argument("--start", type=moment, required=True, help="UTC")
    past.add_argument("--end", type=moment, required=True, help="UTC, exclusive")
    repair = tasks.add_parser("repair", help="Recheck a source for gaps and revisions")
    repair.add_argument("--source", required=True)
    repair.add_argument(
        "--end", type=moment, required=True, help="UTC, exclusive for dated requests"
    )
    repair.add_argument("--hours", type=int, default=24, help="Hours to recheck (1–24)")
    gc = tasks.add_parser("gc", help="Drop expired rows and old versions")
    gc.add_argument(
        "--dry-run", action="store_true", help="Preview retention without writing"
    )
    week = tasks.add_parser(
        "seed",
        help="Fill the past week with thinned samples, after the first start or a gap",
        description="Fill the past week with thinned samples. Most feeds only offer "
        "their newest hours, so run this once after the first start, and again after "
        "the computer was off for days. Hours that already hold samples stay as they "
        "are, so running it twice changes nothing.",
    )
    week.add_argument(
        "--from-dir",
        type=Path,
        help="Take the samples from a folder laid out like data/, without network",
    )


def run_pipeline(args, parser):
    from .collection import pipeline
    from .publishing.jobs import publish_week

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    # One line per run is enough. The result lists every address it asked.
    logging.getLogger("constellation_data.collection.fetch").setLevel(logging.WARNING)
    if args.task == "seed":
        from .collection.seed import seed

        results = seed(args.from_dir)
        print(json.dumps(results, indent=1))
        if any("missing" in result for result in results.values()):
            raise SystemExit(1)
        return
    if args.task not in ("run", "backfill", "repair"):
        report = (
            pipeline.gc(dry_run=args.dry_run)
            if args.task == "gc"
            else getattr(pipeline, args.task)()
        )
        print(json.dumps(report, indent=1))
        if args.task == "gc" and any("error" in item for item in report.values()):
            raise SystemExit(1)
        return
    if args.task == "run" and args.source and not args.once:
        parser.error("--source needs --once")

    stop = Event()
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: stop.set())
    if args.task == "run" and not args.once:
        pipeline.loop(stop, None if args.no_publish else publish_week)
        return
    # A backfill must finish its period, while a scheduled run may wait for its turn.
    fine = ("ok", "busy", "capped") if args.task == "run" else ("ok",)
    failed = False
    try:
        if args.task == "run":
            results = pipeline.run_due(stop, args.source)
        elif args.task == "repair":
            results = [pipeline.repair(args.source, args.end, args.hours)]
        else:
            results = pipeline.backfill(args.source, args.start, args.end, stop)
        for result in results:
            print(json.dumps(asdict(result), default=str), flush=True)
            failed |= result.state not in fine
            if args.task == "repair" and result.waiting:
                failed = True
            if stop.is_set():
                break
    except pipeline.SourceError as exc:
        parser.error(str(exc))
    if args.task == "run" and not args.no_publish and not stop.is_set():
        failed |= not pipeline.published(publish_week)
    if failed or stop.is_set():
        raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(
        description="Collect, publish and check data for Constellation Insights"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    preview = sub.add_parser("preview", help="Preview declarative pages without a lake")
    preview.add_argument(
        "--fixtures", action="store_true", help="Use the bundled offline samples"
    )
    preview.add_argument("--port", type=int, default=8766)
    export = sub.add_parser(
        "export", help="Write the globe and its data to one HTML file"
    )
    export.add_argument(
        "--output", type=Path, default=Path(".local/constellation-insights.html")
    )
    validate = sub.add_parser(
        "validate", help="Validate constellations and algorithms offline"
    )
    publish = sub.add_parser(
        "ingest", help="Import saved samples and registry into Icechunk"
    )
    update = sub.add_parser(
        "refresh", help="Collect and publish one aligned weekly batch"
    )
    derive = sub.add_parser(
        "derive",
        help="Rebuild products from current observations without downloading data",
    )
    derive.add_argument(
        "--dry-run", action="store_true", help="Compute without committing"
    )
    for command in (validate, publish, update, derive):
        command.add_argument(
            "--algorithms",
            type=Path,
            default=ALGORITHMS,
            help="Complete directory of trusted algorithm packages",
        )
    for command in (validate, publish, update):
        command.add_argument("--registry", type=Path, default=REGISTRY)
    update.add_argument(
        "--end", type=datetime.fromisoformat, help="Whole hour with UTC offset"
    )
    update.add_argument(
        "--from-dir",
        type=Path,
        help="Publish a prepared data directory without network access",
    )
    update.add_argument(
        "--dry-run", action="store_true", help="Validate in memory without publishing"
    )
    week = sub.add_parser(
        "publish", help="Publish one week of the collected data, without network"
    )
    week.add_argument(
        "--end",
        type=moment,
        help="Whole UTC hour. A week that ended earlier gets its own branch",
    )
    week.add_argument(
        "--dry-run", action="store_true", help="Validate in memory without publishing"
    )
    add_pipeline(sub)
    args = parser.parse_args()
    if args.command == "preview":
        from constellation_insights.server.preview import build_preview

        from .fixtures import sample

        uvicorn.run(
            build_preview(read=sample if args.fixtures else None),
            host="127.0.0.1",
            port=args.port,
        )
    elif args.command == "pipeline":
        run_pipeline(args, parser)
    elif args.command == "validate":
        from constellation_insights.config.validate import run

        from .fixtures import sample
        from .storage.locations import load_locations

        if problems := [*run(ROOT, read=sample), *load_locations(ROOT)[1]]:
            print(*problems, sep="\n", file=sys.stderr)
            raise SystemExit(1)
        fleet = load_registry(args.registry)
        print(
            json.dumps(
                {
                    "products": [a.key for a in load_algorithms(args.algorithms)],
                    "satellites": len(fleet),
                    "ground": [g["name"] for g in fleet.ground],
                    "phenomenologies": list(PAGES),
                    "groups": list(dict.fromkeys(s["group"] for s in fleet.values())),
                    "feeds": sorted({s["feed"] for s in fleet.values()}),
                }
            )
        )
    elif args.command == "publish":
        from .publishing.jobs import publish_week

        try:
            print(json.dumps(publish_week(args.end, dry_run=args.dry_run)))
        except ValueError as exc:
            raise SystemExit(f"Nothing was published. {exc}") from exc
    elif args.command == "derive":
        from .publishing.jobs import derive as derive_products

        print(
            json.dumps(
                derive_products(algorithms=args.algorithms, dry_run=args.dry_run)
            )
        )
    elif args.command == "refresh":
        from .publishing.jobs import refresh

        print(
            json.dumps(
                refresh(
                    end=args.end,
                    registry=args.registry,
                    algorithms=args.algorithms,
                    source=args.from_dir,
                    dry_run=args.dry_run,
                )
            )
        )
    elif args.command == "ingest":
        from .publishing.jobs import local_writer

        fleet = load_registry(args.registry)
        with local_writer() as repo:
            print(ingest(repo, SAMPLES, registry=fleet, algorithms=args.algorithms))
    else:
        from .plots import overview

        html = overview(Atlas()).document()
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(html, encoding="utf-8")
        print(args.output.resolve())
