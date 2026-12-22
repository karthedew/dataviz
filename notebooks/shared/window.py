"""Resolve the application's shared UTC range for bundled notebook studies."""

import tomllib
from datetime import datetime
from pathlib import Path

from constellation_insights.config.time_range import Calendar

ROOT = Path(__file__).resolve().parents[2]


def interval(state, root=ROOT) -> tuple[datetime, datetime]:
    """Return inclusive start and exclusive end, using the app default in editors."""
    text = (root / "constellation-insights.toml").read_text(encoding="utf-8")
    window = tomllib.loads(text)["app"]["state"]["window"]
    calendar = Calendar.create(window["start"], window["end"], window["options"])
    values = dict(state)
    if not values.keys() & {"window", "from", "to"}:
        values["window"] = window["default"]
    return calendar.interval(values)
