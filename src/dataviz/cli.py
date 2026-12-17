"""Run the notebook tree at one origin, with cacheable local assets."""

import argparse
import json
import logging
import os
import runpy
from datetime import datetime
from pathlib import Path
from threading import Lock

import marimo
import uvicorn
from starlette.applications import Starlette
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .catalog import PAGES, ROOT, routes
from .plots import ASSETS, Figure
from .products import ALGORITHMS, load_algorithms
from .registry import REGISTRY, load_registry
from .store import SAMPLES, Atlas, ingest, repository


def run_notebooks() -> dict[str, Figure]:
    """Run each dashboard graph once with the same pinned reader."""
    atlas = Atlas()
    figures = {}
    for name, path in routes().items():
        app = runpy.run_path(str(path))["app"]
        inputs = {"atlas": atlas}
        if path.stem == "phenomenology":
            inputs["study_key"] = name
        _, definitions = app.run(defs=inputs)
        figures[name] = definitions["overview" if name == "overview" else "dashboard"]
    return figures


class DashboardCache:
    """Swap all pages together after successfully rendering one pinned snapshot."""

    def __init__(self):
        self.lock = Lock()
        self.pinned = bool(os.getenv("DATAVIZ_SNAPSHOT"))
        self.render()
        self.repo = repository()

    def render(self):
        figures = run_notebooks()
        snapshot = figures["overview"].model["snapshot"]
        pages = {
            slug: figure.document(
                assets_url="/assets",
                analysis_url="/analysis/",
                snapshot_url=None if self.pinned else "/api/snapshot",
            )
            for slug, figure in figures.items()
        }
        self.snapshot, self.pages = snapshot, pages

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

    def serve_page(slug):
        def serve(request):
            _, pages = cache.current()
            return HTMLResponse(pages[slug], headers={"Cache-Control": "no-store"})

        return serve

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
            Route("/api/snapshot", status),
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


def main():
    parser = argparse.ArgumentParser(description="Constellation Insights notebook tree")
    parser.add_argument("--port", type=int, default=8765, help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command")
    server = sub.add_parser(
        "serve", help="Run the dashboard and follow published snapshots"
    )
    server.add_argument("--port", type=int, default=8765)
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
    args = parser.parse_args()
    if args.command == "validate":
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
    elif args.command == "derive":
        from .jobs import derive as derive_products

        print(
            json.dumps(
                derive_products(algorithms=args.algorithms, dry_run=args.dry_run)
            )
        )
    elif args.command == "refresh":
        from .jobs import refresh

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
        from .jobs import local_writer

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
