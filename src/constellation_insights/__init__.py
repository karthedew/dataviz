"""Shared state, UI and geography for composable Marimo notebooks."""

from . import places

__all__ = ["app", "page", "places", "project", "state", "ui"]


def project(root=None, *, fixtures: bool = False):
    """Open a trusted project directory containing page declarations."""
    from .science.page import project as load_project

    return load_project(root, fixtures=fixtures)


def page(name: str, *, window: str | None = None, state=None, fixtures: bool = False):
    """Open a page for a preset window or ci.state(). Samples require opt-in."""
    return project(fixtures=fixtures).page(name, window=window, state=state)


def __getattr__(name):
    if name == "ui":
        from importlib import import_module

        return import_module(".ui", __name__)
    raise AttributeError(name)


def app(path="constellation-insights.toml"):
    """Mount the trusted Marimo notebooks listed in a local app declaration."""
    from .server.application import build_app

    return build_app(path)


def state(controls=None):
    """Read local controls, editor defaults or the hosted tab's shared choices."""
    import os
    from types import MappingProxyType

    import marimo as mo

    if controls is not None:
        from .ui import control_values

        return MappingProxyType(control_values(controls))
    if config := os.getenv("CONSTELLATION_INSIGHTS_DEV_CONFIG"):
        from .application import load_app

        return MappingProxyType(dict(load_app(config).state({}).values))
    params = mo.query_params().to_dict() if mo.running_in_notebook() else {}
    return MappingProxyType(
        {
            k.removeprefix("ci_"): str(v)
            for k, v in params.items()
            if k.startswith("ci_") and isinstance(v, (str, int, float))
        }
    )
