"""Shared state, UI and geography for composable Marimo notebooks."""

from .geography import places

__all__ = ["app", "page", "places", "project", "satellite", "state", "ui"]


def project(root=None, *, read=None):
    """Open a trusted project directory containing page declarations.

    ``read(root, address, interval)`` is your own loader. Without it pages show no data.
    """
    from .science.page import project as load_project

    return load_project(root, read=read)


def page(name: str, *, window: str | None = None, state=None, read=None):
    """Open a page for a preset window or ci.state(), with the data ``read`` returns."""
    return project(read=read).page(name, window=window, state=state)


def __getattr__(name):
    if name == "ui":
        from importlib import import_module

        return import_module(".ui", __name__)
    raise AttributeError(name)


def app(path="constellation-insights.toml"):
    """Mount the trusted Marimo notebooks listed in a local app declaration."""
    from .server.application import build_app

    return build_app(path)


def satellite():
    """The satellite whose State of Health page this notebook fills."""
    from .config.session import satellite as current

    return current()


def state(controls=None):
    """Read local controls, editor defaults or the hosted tab's shared choices.

    On a State of Health page ``satellite`` holds the NORAD ID.
    """
    import os
    from types import MappingProxyType

    import marimo as mo

    from .config.session import context, satellite_values

    if controls is not None:
        from .ui import control_values

        values = dict(control_values(controls))
    elif config := os.getenv("CONSTELLATION_INSIGHTS_DEV_CONFIG"):
        from .config.application import load_app

        values = dict(load_app(config).state({}).values)
    else:
        params = mo.query_params().to_dict() if mo.running_in_notebook() else {}
        values = {
            k.removeprefix("ci_"): str(v)
            for k, v in params.items()
            if k.startswith("ci_") and isinstance(v, (str, int, float))
        }
        if (context() or {}).get("satellites"):
            # The host names the satellite. One in the address is not from us.
            values.pop("satellite", None)
    if current := satellite_values():
        values["satellite"] = current["id"]
    return MappingProxyType(values)
