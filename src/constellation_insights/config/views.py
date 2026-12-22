"""Read a notebook's Marimo Studio views without importing or running it.

Studio checks its own projects only when a page is opened. One problem there takes
down every view of the page, so the problems are reported here first.
"""

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

_HEADER = re.compile(r"(?ms)^# /// script\s*$\n(?P<body>(?:^#(?: .*)?$\n)+?)^# ///\s*$")
# Studio serves these names itself. Importing its list would load all of Studio.
RESERVED = frozenset(
    {
        *("_marimo-studio", "api", "assets", "auth", "favicon.ico", "health"),
        *("healthz", "lsp", "mcp", "og", "public", "sse", "studio", "terminal", "ws"),
    }
)


@dataclass(frozen=True)
class Views:
    names: tuple[str, ...]  # the default comes first
    default: str


def studio_views(notebook: Path) -> Views | None:
    """None means an ordinary Marimo notebook with no Studio configuration.

    Raises one ValueError with a line for every problem.
    """
    try:
        settings = _settings(notebook)
        if settings is None:
            return None
        root = _view_root(notebook, settings)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{notebook}: {exc}") from exc
    default = settings["default"]
    names, problems = _discover(notebook.parent, root)
    if default not in names:
        problems.append(f"Studio default {default!r} has no {root}/{default}/view.toml")
    if problems:
        raise ValueError("\n".join(f"{notebook}: {problem}" for problem in problems))
    return Views((default, *(name for name in names if name != default)), default)


def _settings(notebook):
    match = _HEADER.search(notebook.read_text(encoding="utf-8"))
    if match is None:
        return None
    body = "".join(line[2:] + "\n" for line in match["body"].splitlines())
    try:
        tool = tomllib.loads(body).get("tool", {})
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"the script header: {exc}") from exc
    if not isinstance(tool, dict):
        raise TypeError("the script header: tool must be a table")
    settings = tool.get("marimo-studio")
    if settings is None:
        return None
    if not isinstance(settings, dict):
        raise TypeError("[tool.marimo-studio] must be a table")
    if not isinstance(settings.get("default"), str):
        raise TypeError('[tool.marimo-studio] needs default = "<view>"')
    return settings


def _view_root(notebook, settings):
    value = settings.get("view_root", f"studio/{notebook.stem}")
    path = PurePosixPath(value) if isinstance(value, str) else PurePosixPath()
    if not path.parts or path.is_absolute() or ".." in path.parts:
        raise ValueError(
            "[tool.marimo-studio] view_root must be a folder beside the notebook, "
            'such as "views"'
        )
    for folder in (path, *path.parents)[:-1]:
        if (notebook.parent / folder).is_symlink():
            raise ValueError(f"{folder} is a symlink, which Studio refuses")
    return path


def _discover(folder, root):
    """The view names under `root`, and why Studio would refuse the others."""
    names, problems = [], []
    entries = (folder / root).iterdir() if (folder / root).is_dir() else ()
    for entry in sorted(entries):
        # Studio stages a new view under such a name and ignores it too.
        if entry.name.startswith(".marimo-studio-"):
            continue
        manifest = entry / "view.toml"
        at = f"{root}/{entry.name}"
        if entry.is_symlink():
            problems.append(f"{at} is a symlink, which Studio refuses")
        elif manifest.is_symlink():
            problems.append(f"{at}/view.toml is a symlink, which Studio refuses")
        elif not manifest.is_file():
            continue
        elif entry.name in RESERVED:
            problems.append(f"{at}: Studio reserves the view name {entry.name!r}")
        elif not re.fullmatch("[a-z][a-z0-9-]*", entry.name):
            problems.append(
                f"{at}: a view name must be lowercase letters, digits and -"
            )
        names.append(entry.name)
    return names, problems
