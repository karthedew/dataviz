"""Find the project's own reader for the globe. This library loads no observations."""

from importlib import import_module


def source(app):
    """The module that ``overview`` names under ``[app]``. It supplies three functions.

    - ``publications()`` returns None for a fixed view. Otherwise it returns an object
      with ``current()`` and ``resolve(app, params, preferences)``.
    - ``warm(app)`` prepares the first page.
    - ``render_atlas(app, directory, interval, selection)`` returns the HTML.
    """
    if app.overview is None:
        raise ValueError(
            "app.overview: name the module that loads the globe's data, for example "
            'overview = "constellation_data.overview"'
        )
    return import_module(app.overview)
