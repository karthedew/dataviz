"""One page composition path for notebooks and kernel-free previews."""

import os
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from runpy import run_path
from types import SimpleNamespace

import pandas as pd

from ..config.declare import Phenomenon, load_pages
from ..notebook_state.time_range import duration, state_interval
from ..ui import dashboard
from ..ui.components import PANELS, metric


@dataclass(frozen=True)
class Selection:
    """The observations of one page and interval, supplied by the notebook."""

    rows: pd.DataFrame
    units: dict[str, str]
    description: str
    start: datetime
    end: datetime

    def frame(self):
        return self.rows.copy()


@dataclass(frozen=True)
class View:
    page: Phenomenon
    data: Selection | None
    metrics: SimpleNamespace
    panels: SimpleNamespace

    def _repr_html_(self):
        spec, data = self.page, self.data
        status = "Coverage pending"
        notes = ""
        if data is not None:
            status = f"Offline sample · {data.start:%d %b %Y %H:%M} – {data.end:%d %b %Y %H:%M} UTC"
            notes = " ".join([data.description, *spec.caveats])
        return dashboard(
            spec.title,
            *vars(self.panels).values(),
            summary=spec.summary,
            metrics={
                item.label: f"{item.text} {item.unit}".strip()
                for item in vars(self.metrics).values()
            },
            status=status,
            note=notes,
            accent=spec.accent,
        ).text


@dataclass(frozen=True)
class Page:
    manifest: Phenomenon
    data: Selection | None
    window: str | None
    use_builder: bool = True

    def read(self, alias):
        if alias not in self.manifest.reads:
            raise KeyError(f"Unknown read {alias!r} for {self.manifest.id}")
        if self.data is None:
            raise LookupError("Coverage pending")
        return self.data

    def show(self, *components):
        spec = self.manifest
        if self.data is None:
            return View(spec, None, SimpleNamespace(), SimpleNamespace())
        builder = spec.file.with_name("page.py")
        if self.use_builder and not components and builder.is_file():
            view = run_path(str(builder))["build"](replace(self, use_builder=False))
            if not isinstance(view, View):
                raise TypeError(f"{builder}: build(page) must return a View")
            return view
        try:
            metrics = {m["id"]: metric(self.data, **m) for m in spec.metrics}
            if not components:
                built = []
                for panel in spec.panels:
                    args = dict(panel)
                    kind = args.pop("kind")
                    if kind not in PANELS:
                        raise ValueError(f"Unsupported panel {kind!r}")
                    built.append(PANELS[kind](self.data, **args))
                components = built
            panels = {component.id: component for component in components}
            if len(panels) != len(components):
                raise ValueError("Duplicate component ID")
        except (ValueError, TypeError) as exc:
            raise ValueError(f"{spec.file}: {exc}") from exc
        return View(
            spec, self.data, SimpleNamespace(**metrics), SimpleNamespace(**panels)
        )


@dataclass(frozen=True)
class Project:
    """A trusted local project. Its builders are executable Python."""

    root: Path
    pages: dict[str, Phenomenon]
    # read(root, address, interval) returns a Selection. None shows no data.
    read: Callable | None = None

    def page(self, name, *, window=None, state=None):
        """Use the shared interval or preset, falling back to the page default."""
        if name not in self.pages:
            raise ValueError(f"Unknown page {name!r}")
        if state is not None and window is not None:
            raise ValueError("Choose either window or state")
        shared = state or {}
        return bind(
            self.pages[name],
            read=self.read,
            window=shared.get("window", window),
            interval=state_interval(shared),
            root=self.root,
        )


def project(root=None, *, read=None):
    """Resolve a project independently of the wheel installation directory.

    The library reads no observations. ``read(root, address, interval)`` is the
    caller's own loader and returns a Selection.
    """
    if root is not None:
        root = Path(root).resolve()
        config = root / "constellation-insights.toml"
    elif path := os.getenv("CONSTELLATION_INSIGHTS_CONFIG"):
        config = Path(path).resolve(strict=True)
        root = config.parent
    else:
        cwd = Path.cwd()
        root = next(
            (
                d
                for d in (cwd, *cwd.parents)
                if (d / "constellation-insights.toml").is_file()
            ),
            cwd,
        )
        config = root / "constellation-insights.toml"
    if not (root / "phenomenologies").is_dir():
        raise ValueError(
            f"No phenomenologies directory at {root}. Use ci.project(path)."
        )
    pages, errors = load_pages(root)
    if errors:
        raise ValueError("\n".join(map(str, errors)))
    if config.is_file():
        deploy = tomllib.loads(config.read_text()).get("deploy", {})
        if "phenomenologies" in deploy:
            selected = deploy["phenomenologies"]
            if not isinstance(selected, list) or not all(
                isinstance(s, str) for s in selected
            ):
                raise ValueError(
                    f"{config}: deploy.phenomenologies requires a list of names"
                )
            if missing := set(selected) - pages.keys():
                raise ValueError(f"{config}: unknown pages {sorted(missing)}")
            pages = {key: value for key, value in pages.items() if key in selected}
    return Project(root, pages, read)


def bind(spec, *, read, window, root, interval=None):
    if interval is None:
        window = spec.window if window is None else window
        if window not in (spec.windows or (spec.window,)):
            raise ValueError(f"{spec.file}: unsupported window {window!r}")
        interval = duration(window)
    if len(spec.reads) != 1 or any(
        (spec.context, spec.fields, spec.filters, spec.list, spec.map, spec.record)
    ):
        raise ValueError(
            f"{spec.file}: preview supports one read, metrics and panels only"
        )
    (address,) = next(iter(spec.reads.values()))
    data = read(root, address, interval) if read else None
    return Page(spec, data, window)


def check_page(spec, root, read):
    """Validate every window of the caller's data without executing contributed Python."""
    for window in spec.windows or (spec.window,):
        page = bind(spec, read=read, window=window, root=root)
        replace(page, use_builder=False).show()
