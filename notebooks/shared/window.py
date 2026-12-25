"""Resolve the application's shared UTC range for notebook studies."""

import tomllib
from datetime import datetime, timedelta
from pathlib import Path

from constellation_data.storage.mode import published
from constellation_insights.notebook_state.time_range import Calendar, state_interval

ROOT = Path(__file__).resolve().parents[2]


def interval(state, root=ROOT) -> tuple[datetime, datetime]:
    """Return inclusive start and exclusive end, using the app default in editors."""
    text = (root / "constellation-insights.toml").read_text(encoding="utf-8")
    window = tomllib.loads(text)["app"]["state"]["window"]
    calendar = Calendar.create(window["start"], window["end"], window["options"])
    values = dict(state)
    if not values.keys() & {"window", "from", "to"}:
        values["window"] = window["default"]
    if published():
        if bounds := state_interval(values):
            return bounds
        from notebooks.shared.publication import atlas

        end = datetime.fromisoformat(atlas().publication["end"])
        calendar = Calendar(end - timedelta(days=7), end)
    return calendar.interval(values)
