"""Run notebook commands without importing the weekly pipeline."""

import argparse
from pathlib import Path


def commands():
    parser = argparse.ArgumentParser(
        prog="ci", description="Build a Marimo application"
    )
    sub = parser.add_subparsers(dest="action", required=True)
    config = Path("constellation-insights.toml")
    app = sub.add_parser("app", help="Serve the registered notebooks in run mode")
    app.add_argument("path", nargs="?", type=Path, default=config)
    app.add_argument("--port", type=int, default=8766)
    app.add_argument("--host", default="127.0.0.1")
    app.add_argument("--check", action="store_true", help="List routes without serving")
    dev = sub.add_parser("dev", help="Create or edit a notebook locally")
    dev.add_argument("name", help="Page ID, new study name or relative .py path")
    dev.add_argument(
        "--preview",
        action="store_true",
        help="Run inside the local app instead of opening the editor",
    )
    dev.add_argument(
        "--headless",
        action="store_true",
        help="Keep the editor in the terminal without opening a browser",
    )
    dev.add_argument("--port", type=int)
    dev.add_argument(
        "--satellite",
        metavar="NORAD_ID",
        help="Satellite for a State of Health notebook that several share",
    )
    register = sub.add_parser("register", help="Add a notebook to the local TOML menu")
    register.add_argument("name", help="Study name or relative .py path")
    register.add_argument("--title", help="Label in the menu")
    check = sub.add_parser(
        "check", help="Validate the declaration and check the notebooks it names"
    )
    for command in (dev, register, check):
        command.add_argument("--config", type=Path, default=config)
    args = parser.parse_args()
    try:
        if args.action == "app":
            if args.check:
                from ..authoring.development import list_routes

                list_routes(args.path)
            else:
                import uvicorn

                from .. import app as application

                uvicorn.run(application(args.path), host=args.host, port=args.port)
        else:
            from ..authoring.development import check_app, develop, register_page

            if args.action == "dev":
                develop(
                    args.config,
                    args.name,
                    args.preview,
                    args.headless,
                    args.port,
                    args.satellite,
                )
            elif args.action == "register":
                register_page(args.config, args.name, args.title)
            else:
                check_app(args.config)
    except (OSError, ValueError, TypeError) as exc:
        parser.error(str(exc))
