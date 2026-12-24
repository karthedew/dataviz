"""Run the notebook tree at one origin, with cacheable local assets."""

import argparse
import json
import logging
import os
import runpy
import signal
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, Lock

import marimo
import uvicorn
from starlette.applications import Starlette
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from constellation_insights.config.catalog import PAGES, ROOT, SOH_NOTEBOOK, routes
from constellation_insights.config.registry import REGISTRY, load_registry
from constellation_insights.server import imagery

from .plots import ASSETS, Figure
from .publishing.products import ALGORITHMS, load_algorithms
from .storage.history import RangeAtlas, publications, utc
from .storage.store import SAMPLES, Atlas, ingest, repository, weeks


def run_notebooks(atlas: Atlas | None = None) -> dict[str, Figure]:
    """Run each dashboard graph once with the same pinned reader."""
    atlas = atlas or Atlas()
    figures = {}
    for name, path in routes().items():
        app = runpy.run_path(str(path))["app"]
        inputs = {"atlas": atlas}
        if path.stem == "phenomenology":
            inputs["study_key"] = name
        _, definitions = app.run(defs=inputs)
        figures[name] = definitions["overview" if name == "overview" else "dashboard"]
    return figures


def run_soh_notebook(atlas: Atlas, body_id: str, *, data=None) -> Figure:
    """Run the generic notebook for one body on the selected publication."""
    from .health import collection, select

    _, selected = select(data if data is not None else collection(atlas), body_id)
    app = runpy.run_path(str(SOH_NOTEBOOK))["app"]
    _, definitions = app.run(
        defs={"atlas": atlas, "body_id": body_id, "soh_data": selected}
    )
    return definitions["dashboard"]


class DashboardCache:
    """Swap all pages together after successfully rendering one pinned snapshot."""

    def __init__(self):
        self.lock = Lock()
        self.pinned = bool(os.getenv("CONSTELLATION_INSIGHTS_SNAPSHOT"))
        self.render()
        self.repo = repository()
        self.previous = None

    def historical(self, snapshot, slug):
        """One extra rendered week at most. A history request never moves main."""
        with self.lock:
            if self.pinned or snapshot not in weeks(self.repo).values():
                raise LookupError("This replay is no longer available")
            if not self.previous or self.previous[0] != snapshot:
                figures = run_notebooks(Atlas(self.repo, snapshot=snapshot))
                self.previous = (
                    snapshot,
                    {
                        key: fig.document(
                            assets_url="/assets", analysis_url="/analysis/"
                        )
                        for key, fig in figures.items()
                    },
                )
            return self.previous[1][slug]

    def render(self):
        figures = run_notebooks()
        latest = figures["overview"].atlas
        soh = figures["overview"].model["soh"]
        snapshot = figures["overview"].model["snapshot"]
        pages = {
            slug: figure.document(
                assets_url="/assets",
                analysis_url="/analysis/",
                snapshot_url=None if self.pinned else "/api/snapshot",
            )
            for slug, figure in figures.items()
        }
        self.latest, self.soh, self.snapshot, self.pages = latest, soh, snapshot, pages

    def current(self):
        # Sync Starlette endpoints run in the thread pool, outside the ASGI loop.
        with self.lock:
            try:
                if not self.pinned and self.repo.lookup_branch("main") != self.snapshot:
                    self.render()
            except Exception:
                logging.getLogger(__name__).exception(
                    "Keeping the last successfully rendered dashboards"
                )
            return self.snapshot, self.pages


def build_app() -> Starlette:
    cache = DashboardCache()

    def status(request):
        snapshot, _ = cache.current()
        return JSONResponse(
            {"snapshot": snapshot}, headers={"Cache-Control": "no-store"}
        )

    def history(request):
        from .storage.lake import Lake

        sources = Lake().status().get("sources", {})
        return JSONResponse(
            {
                "weeks": publications(cache.latest, pinned=cache.pinned),
                "pinned": cache.pinned,
                "latest": cache.latest.publication["end"],
                "sources": [
                    {
                        "source": key,
                        "last": value.get("last_success"),
                        "state": value.get("state"),
                        "added": value.get("added", 0),
                        "revised": value.get("revised", 0),
                    }
                    for key, value in sorted(sources.items())
                ],
            },
            headers={"Cache-Control": "no-store"},
        )

    def serve_page(slug):
        def serve(request):
            params = request.query_params
            if "from" in params or "to" in params:
                from . import plots

                cache.current()
                try:
                    atlas = RangeAtlas(
                        cache.repo,
                        publications(cache.latest, pinned=cache.pinned),
                        utc(params.get("from", "")),
                        utc(params.get("to", "")),
                    )
                except ValueError, OverflowError:
                    return HTMLResponse(
                        "<p>Choose an available UTC range of up to 30 days. "
                        f'<a href="{request.url.path}">Return to latest</a></p>',
                        status_code=400,
                    )
                if slug == "overview":
                    figure = plots.overview(atlas)
                elif slug == "volcanology":
                    figure = plots.volcanology(atlas)
                else:
                    figure = plots.dashboard(atlas, slug, atlas.study(slug))
                return HTMLResponse(
                    figure.document(assets_url="/assets", analysis_url="/analysis/"),
                    headers={"Cache-Control": "no-store"},
                )
            if pin := request.query_params.get("snapshot"):
                try:
                    html = cache.historical(pin, slug)
                except LookupError:
                    return HTMLResponse(
                        '<p>Week unavailable. <a href="/">Return to latest</a></p>',
                        status_code=404,
                    )
                return HTMLResponse(html, headers={"Cache-Control": "no-store"})
            _, pages = cache.current()
            return HTMLResponse(pages[slug], headers={"Cache-Control": "no-store"})

        return serve

    def serve_soh(request):
        cache.current()
        params = request.query_params
        try:
            if "from" in params or "to" in params:
                atlas = RangeAtlas(
                    cache.repo,
                    publications(cache.latest, pinned=cache.pinned),
                    utc(params.get("from", "")),
                    utc(params.get("to", "")),
                )
                data, following = None, False
            elif snapshot := params.get("snapshot"):
                if (
                    snapshot
                    not in publications(cache.latest, pinned=cache.pinned).values()
                ):
                    raise LookupError("This publication is no longer available")
                atlas = Atlas(cache.repo, snapshot=snapshot)
                data, following = None, False
            else:
                # Read both references under the same lock to keep one snapshot.
                with cache.lock:
                    atlas, data = cache.latest, cache.soh
                following = not cache.pinned
            figure = run_soh_notebook(atlas, request.path_params["body"], data=data)
        except ValueError, OverflowError:
            return HTMLResponse(
                "<p>Choose an available UTC range of up to 30 days. "
                '<a href="/">Return to overview</a></p>',
                status_code=400,
            )
        except LookupError:
            return HTMLResponse(
                '<p>Body or publication unavailable. <a href="/">Return to overview</a></p>',
                status_code=404,
            )
        return HTMLResponse(
            figure.document(
                assets_url="/assets",
                analysis_url="/analysis/",
                snapshot_url="/api/snapshot" if following else None,
            ),
            headers={"Cache-Control": "no-store"},
        )

    # Keep arbitrary Python edits in the authenticated local editor. The
    # analysis route runs only the notebook's own cells, per browser session.
    analysis = (
        marimo.create_asgi_app(include_code=True)
        .with_app(path="/analysis", root=str(ROOT / "notebooks/analysis.py"))
        .build()
    )
    return Starlette(
        routes=[
            Mount("/assets", StaticFiles(directory=ASSETS)),
            *imagery.routes(),
            Route("/api/snapshot", status),
            Route("/api/history", history),
            Route("/soh/{body}/", serve_soh, name="soh"),
            *(
                Route(
                    "/" if key == "overview" else f"/{key}/",
                    serve_page(key),
                    name=key,
                )
                for key in routes()
            ),
            Mount("/", app=analysis),
        ]
    )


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
    parser = argparse.ArgumentParser(description="Constellation Insights notebook tree")
    parser.add_argument("--port", type=int, default=8765, help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command")
    server = sub.add_parser(
        "serve", help="Run the dashboard and follow published snapshots"
    )
    server.add_argument("--port", type=int, default=8765)
    preview = sub.add_parser("preview", help="Preview declarative pages without a lake")
    preview.add_argument(
        "--fixtures", action="store_true", help="Use the bundled offline samples"
    )
    preview.add_argument("--port", type=int, default=8766)
    export = sub.add_parser("export", help="Write a fixed offline snapshot")
    export.add_argument("--output", type=Path, default=Path(".local/orbital.html"))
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

        if problems := run(ROOT, read=sample):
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
    elif args.command == "export":
        figures = run_notebooks()
        html = figures["overview"].document(
            pages={k: f.model for k, f in figures.items()}
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(html, encoding="utf-8")
        print(args.output.resolve())
    else:
        uvicorn.run(build_app(), host="127.0.0.1", port=args.port)
