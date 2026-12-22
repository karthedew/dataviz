"""Local author tools. A draft is never registered implicitly."""

import ast
import json
import keyword
import os
import re
import subprocess
import sys
from dataclasses import replace
from html import escape
from importlib.metadata import version
from pathlib import Path

from ..config.application import Notebook, load_app
from ..config.views import studio_views

# The theme colours Marimo's own controls, and views.html.tmpl is always dark.
STUDIO = """# /// script
# requires-python = ">=3.14,<3.15"
#
# [tool.marimo-studio]
# default = "observations"
# view_root = "views"
#
# [tool.marimo.display]
# theme = "dark"
# ///

"""


def list_routes(config):
    app = load_app(config)
    if app.shell == "atlas":
        print("/p/overview/  Constellation view", flush=True)
    for page in app.pages:
        print(f"/p/{page.id}/  {page.title}  {page.notebook}", flush=True)
        for view in page.views.names[1:] if page.views else ():
            print(f"/p/{page.id}/{view}/  {page.title}, {view} view", flush=True)
    for id, satellite in app.satellites.items():
        notebook = app.satellites.notebook(id) or "No State of Health notebook"
        print(f"/soh/{id}/  {satellite.name}  {notebook}", flush=True)
    return app


def _notebooks(app):
    """Every notebook the application serves. Satellites can share one."""
    health = map(app.satellites.notebook, app.satellites)
    return list(
        dict.fromkeys([*(p.notebook for p in app.pages), *filter(None, health)])
    )


def check_sources(app):
    """Compile Python without executing it and reject ambiguous study imports.

    The app runs all notebooks in one process, where two studies can both have
    a filters.py. A bare import would give one of them the other's module.
    """
    problems = []
    for notebook in _notebooks(app):
        folder = notebook.parent
        # A folder that holds one study can also have modules of its own.
        files = [notebook]
        if notebook.name == "notebook.py" and folder != app.root:
            files += sorted(
                file
                for file in folder.rglob("*.py")
                if file != notebook
                and not any(
                    part.startswith(".")
                    or part in {"__pycache__", "__marimo__", "node_modules"}
                    for part in file.relative_to(folder).parts[:-1]
                )
            )
        for file in files:
            try:
                imports = list(_imports(file))
            except SyntaxError as error:
                problems.append(f"{file}:{error.lineno}: {error.msg}")
                continue
            if folder == app.root:
                continue
            for line, name in imports:
                for local in dict.fromkeys((file.parent, folder)):
                    if not (
                        (local / f"{name}.py").is_file()
                        or any((local / name).glob("*.py"))
                    ):
                        continue
                    path = local.relative_to(app.root)
                    package = ".".join(path.parts)
                    if all(map(_importable, path.parts)):
                        fix = f"from {package} import {name}"
                    else:
                        fix = f"{path} needs a name that Python can import first"
                    problems.append(
                        f"{file}:{line}: import {name} from its project path: {fix}"
                    )
                    break
    if problems:
        raise ValueError("\n".join(problems))


def _importable(folder):
    return folder.isidentifier() and not keyword.iskeyword(folder)


def _imports(file):
    """The first part of each absolute import, with its line."""
    tree = ast.parse(file.read_text(encoding="utf-8"), filename=str(file))
    # Parsing alone accepts errors such as a return outside a function. Compile
    # the tree for Python's complete syntax checks, but never execute helpers.
    compile(tree, str(file), "exec")
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and not node.level:
            names = [node.module]
        for name in names:
            yield node.lineno, name.split(".")[0]


def check_app(config):
    app = list_routes(config)
    check_sources(app)
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "marimo",
            "check",
            "--strict",
            *map(str, _notebooks(app)),
        ],
        check=False,
    )
    if result.returncode:
        raise SystemExit(result.returncode)


def target(config, app, name):
    root = config.resolve().parent
    studies = root / "notebooks/phenomenologies"
    if name.endswith(".py"):
        path = (root / name).resolve()
        key = path.parent.name if path.name == "notebook.py" else path.stem
    else:
        for page in app.pages:
            if page.id == name:
                return page
        path = (studies / name / "notebook.py").resolve()
        key = name
    if not path.is_relative_to(root) or path.suffix != ".py":
        raise ValueError("Choose a notebook inside the project")
    for page in app.pages:
        if page.notebook == path:
            return page
    # A new study must be able to import modules from its own folder.
    draft = path.parent.parent == studies and not path.exists()
    if not re.fullmatch("[a-z][a-z0-9_-]*", key) or (
        draft and not _importable(path.parent.name)
    ):
        raise ValueError("Use a lowercase name such as aurora or solar_wind")
    if app.shell == "atlas" and key == "overview":
        raise ValueError("overview is reserved for the globe")
    if app.satellites and key == "soh":
        raise ValueError("soh is reserved for State of Health pages")
    if any(p.id == key for p in app.pages):
        raise ValueError(f"Another notebook already uses {key!r}")
    title = key.replace("_", " ").replace("-", " ").title()
    return Notebook(
        key, title, path, views=studio_views(path) if path.is_file() else None
    )


def bound(app, page):
    """The satellites that use this file as their State of Health notebook."""
    catalog = app.satellites
    return [id for id in catalog if catalog.notebook(id) == page.notebook]


def select_satellite(app, page, chosen, preview=False):
    """Choose the satellite a notebook opens with. Only a shared file needs help."""
    path = page.notebook.relative_to(app.root).as_posix()
    users = bound(app, page)
    if chosen is not None:
        if chosen not in app.satellites:
            raise ValueError(f"Unknown satellite {chosen!r}")
        if preview and chosen not in users:
            name = app.satellites[chosen].name
            raise ValueError(f"{path} is not the soh_notebook of {name}")
        return chosen
    if len(users) > 1:
        raise ValueError(
            f"{path} is used by several satellites. Add --satellite <NORAD ID>."
        )
    return users[0] if users else None


def starter(page, *, studio=False):
    """Write a new notebook, with one Studio view beside it for a new study."""
    here = Path(__file__)
    template = here.with_name("starter.py.tmpl").read_text()
    code = template.replace("__MARIMO_VERSION__", version("marimo")).replace(
        "__TITLE__", json.dumps(page.title)
    )
    page.notebook.parent.mkdir(parents=True, exist_ok=True)
    if studio:
        code = STUDIO + code
        view = page.notebook.parent / "views/observations"
        view.mkdir(parents=True)
        (view / "view.toml").write_text(
            'schema = 1\nprovider = "marimo-studio/vanilla"\n', encoding="utf-8"
        )
        html = here.with_name("views.html.tmpl").read_text()
        (view / "index.html").write_text(
            html.replace("__TITLE__", escape(page.title)), encoding="utf-8"
        )
    with page.notebook.open("x", encoding="utf-8") as notebook:
        notebook.write(code)


def develop(config, name, preview=False, headless=False, port=None, satellite=None):
    app = load_app(config)
    page = target(config, app, name)
    satellite = select_satellite(app, page, satellite, preview)
    if not page.notebook.exists():
        starter(page, studio=not name.endswith(".py"))
        print(f"Created {page.notebook}", flush=True)
        page = replace(page, views=studio_views(page.notebook))
    if satellite:
        print(f"Opening for {app.satellites[satellite].name}", flush=True)
    elif page not in app.pages:
        print(
            f"Draft only. To add it to the menu, run: uv run ci register {name}",
            flush=True,
        )
    if preview:
        import uvicorn

        from ..server.application import mount_app

        start = f"soh/{satellite}" if satellite else page.id
        if not satellite:
            app = replace(app, pages=(page, *(p for p in app.pages if p != page)))
        uvicorn.run(
            mount_app(app, start=start),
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
    # The project comes first, so a study imports its own modules as in the app.
    paths = [str(app.root), os.environ.get("PYTHONPATH")]
    env = {
        **os.environ,
        "CONSTELLATION_INSIGHTS_DEV_CONFIG": str(config.resolve()),
        "PYTHONPATH": os.pathsep.join(filter(None, paths)),
    }
    env.pop("CONSTELLATION_INSIGHTS_DEV_SATELLITE", None)
    if satellite:
        env["CONSTELLATION_INSIGHTS_DEV_SATELLITE"] = satellite
    os.execve(sys.executable, args, env)


def register_page(config, name, title=None):
    app = load_app(config)
    page = target(config, app, name)
    if page in app.pages:
        print(f"{page.id} is already registered")
        return
    path = page.notebook.relative_to(config.resolve().parent).as_posix()
    if users := bound(app, page):
        names = ", ".join(app.satellites[id].name for id in users)
        raise ValueError(
            f"{path} already belongs to {names}. It needs no [[app.pages]] entry."
        )
    if not page.notebook.is_file():
        raise ValueError(f"No notebook at {page.notebook}. Run ci dev {name} first.")
    label = page.title if title is None else title
    if not label.strip():
        raise ValueError("Choose a nonempty title")
    with config.open("a", encoding="utf-8") as output:
        output.write(
            f'\n\n[[app.pages]]\nid = "{page.id}"\ntitle = {json.dumps(label, ensure_ascii=False)}\n'
            f"notebook = {json.dumps(path, ensure_ascii=False)}\n"
        )
    print(f"Added /p/{page.id}/ to {config}. Review the notebook and config together.")
