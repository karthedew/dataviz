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
    from .notebook_state.session import satellite as current

    return current()


def state(controls=None):
    """Read local controls, editor defaults or the hosted tab's shared choices.

    On a State of Health page ``satellite`` holds the NORAD ID.
    """
    from .notebook_state.session import state as current

    return current(controls)
