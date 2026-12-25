"""Notebook components. Each module loads only when a notebook uses it."""

from importlib import import_module

from .inputs import control_values as control_values
from .inputs import controls as controls
from .inputs import time_range as time_range
from .shell import dashboard as dashboard

# No module shares a name with something it provides. Importing the module would
# otherwise replace the function on this package.
_HOMES = {
    ".studies": ("study", "title"),
    ".layout": ("region", "row", "grid", "workspace", "open_view", "shared"),
    "..notebook_state.selections": ("selection", "interval"),
    ".linked": ("table", "time_series", "details", "solar_disk", "link", "result"),
    ".content": ("metrics", "bars", "panel"),
    "..notebook_state.values": ("value",),
    ".earth": ("atlas", "map", "points", "outlines", "hull"),
    ".components": ("hist", "metric"),
    ".solar_views": ("space_weather_forecast", "planetary_kp", "solar_activity"),
}
_LAZY = {name: module for module, names in _HOMES.items() for name in names}


def __getattr__(name):
    if name in _LAZY:
        return getattr(import_module(_LAZY[name], __name__), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
