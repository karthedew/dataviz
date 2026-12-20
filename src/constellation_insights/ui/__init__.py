"""Notebook components. Data-specific panels load only when requested."""

from .inputs import control_values as control_values
from .inputs import controls as controls
from .inputs import time_range as time_range
from .shell import dashboard as dashboard


def __getattr__(name):
    if name in ("hist", "metric"):
        from . import components

        return getattr(components, name)
    raise AttributeError(name)
