"""Local author tools. A draft is never registered implicitly."""

import json
import os
import re
import subprocess
import sys
from dataclasses import replace
from importlib.metadata import version
from pathlib import Path

from .application import Notebook, load_app


def list_routes(config):
    app = load_app(config)
    if app.shell == "atlas":
        print("/p/overview/  Constellation view", flush=True)
    for page in app.pages:
        print(f"/p/{page.id}/  {page.title}  {page.notebook}", flush=True)
    return app


def check_app(config):
    app = list_routes(config)
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "marimo",
            "check",
            "--strict",
            *(str(p.notebook) for p in app.pages),
        ],
        check=False,
    )
    if result.returncode:
        raise SystemExit(result.returncode)


def target(config, app, name):
    root = config.resolve().parent
    if name.endswith(".py"):
        path = (root / name).resolve()
        key = path.parent.name if path.name == "notebook.py" else path.stem
    else:
        for page in app.pages:
            if page.id == name:
                return page
        path = (root / "phenomenologies" / name / "notebook.py").resolve()
        key = name
    if not path.is_relative_to(root) or path.suffix != ".py":
        raise ValueError("Choose a notebook inside the project")
    for page in app.pages:
        if page.notebook == path:
            return page
    if not re.fullmatch("[a-z][a-z0-9_-]*", key):
        raise ValueError("Use a lowercase name such as aurora or solar_wind")
    if app.shell == "atlas" and key == "overview":
        raise ValueError("overview is reserved for the globe")
    if any(p.id == key for p in app.pages):
        raise ValueError(f"Another notebook already uses {key!r}")
    return Notebook(key, key.replace("_", " ").replace("-", " ").title(), path)


def starter(page):
    template = Path(__file__).with_name("starter.py.tmpl").read_text()
    code = template.replace("__MARIMO_VERSION__", version("marimo")).replace(
        "__TITLE__", json.dumps(page.title)
    )
    page.notebook.parent.mkdir(parents=True, exist_ok=True)
    with page.notebook.open("x", encoding="utf-8") as notebook:
        notebook.write(code)


def develop(config, name, preview=False, headless=False, port=None):
    app = load_app(config)
    page = target(config, app, name)
    if not page.notebook.exists():
        starter(page)
        print(f"Created {page.notebook}", flush=True)
    if page not in app.pages:
        print(
            f"Draft only. To add it to the menu, run: uv run ci register {name}",
            flush=True,
        )
    if preview:
        import uvicorn

        from .server.application import mount_app

        pages = (page, *(p for p in app.pages if p != page))
        uvicorn.run(
            mount_app(replace(app, pages=pages), start=page.id),
            host="127.0.0.1",
            port=port or 8767,
        )
        return
    # Use the project's interpreter so the editor sees the same package as the app.
    args = [
        sys.executable,
        "-m",
        "marimo",
        "edit",
        "--host",
        "127.0.0.1",
        "--token",
        "--no-sandbox",
        "--skip-update-check",
    ]
    if headless:
        args.append("--headless")
    if port is not None:
        args.extend(["--port", str(port)])
    args.append(str(page.notebook))
    os.execve(
        sys.executable,
        args,
        {**os.environ, "CONSTELLATION_INSIGHTS_DEV_CONFIG": str(config.resolve())},
    )


def register_page(config, name, title=None):
    app = load_app(config)
    page = target(config, app, name)
    if page in app.pages:
        print(f"{page.id} is already registered")
        return
    if not page.notebook.is_file():
        raise ValueError(f"No notebook at {page.notebook}. Run ci dev {name} first.")
    label = page.title if title is None else title
    if not label.strip():
        raise ValueError("Choose a nonempty title")
    path = page.notebook.relative_to(config.resolve().parent).as_posix()
    with config.open("a", encoding="utf-8") as output:
        output.write(
            f'\n\n[[app.pages]]\nid = "{page.id}"\ntitle = {json.dumps(label, ensure_ascii=False)}\n'
            f"notebook = {json.dumps(path, ensure_ascii=False)}\n"
        )
    print(f"Added /p/{page.id}/ to {config}. Review the notebook and config together.")
