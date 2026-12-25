"""Native Marimo inputs for the same state used by hosted notebooks."""

import os
from datetime import UTC

import marimo as mo

from ..config.application import load_app
from ..notebook_state.time_range import Calendar, parse_interval, stamp


def _together(inputs):
    """One control with a value per name, drawn as a row instead of a data tree."""
    fields = "".join(f"<div>{{{name}}}</div>" for name in inputs)
    style = "display:flex;flex-wrap:wrap;gap:8px 20px;align-items:center"
    return mo.ui.batch(mo.Html(f'<div style="{style}">{fields}</div>'), inputs)


def time_range(*, start, end, options=("6h", "24h"), default="24h", label="Time range"):
    """A preset or a custom UTC interval. Read it in another cell with ci.state(widget)."""
    if default not in options:
        raise ValueError("The default time range must be one of the presets.")
    calendar = Calendar.create(start, end, options)
    initial, cutoff = calendar.interval({"window": default})

    # Marimo's datetime-local component displays wall times without a timezone.
    def picker(title, value):
        return mo.ui.datetime(
            start=calendar.start.replace(tzinfo=None),
            stop=calendar.end.replace(tzinfo=None),
            value=value.replace(tzinfo=None),
            label=title,
        )

    return _together(
        {
            "window": mo.ui.dropdown([*options, "Custom"], value=default, label=label),
            "from": picker("Custom start (UTC)", initial),
            "to": picker("Custom end (UTC, exclusive)", cutoff),
        }
    )


def control_values(controls):
    """Return either a named preset or the UTC pair, never stale hidden values."""
    values = dict(controls.value)
    if isinstance(values.get("window"), dict):
        values.update(values.pop("window"))
    if {"window", "from", "to"} <= values.keys() and not isinstance(
        values["from"], str
    ):
        start, end = values.pop("from"), values.pop("to")
        if values["window"] == "Custom":
            if start is None or end is None:
                raise ValueError("Choose both a start and an end.")
            start, end = parse_interval(
                start.replace(tzinfo=UTC), end.replace(tzinfo=UTC)
            )
            del values["window"]
            values.update({"from": stamp(start), "to": stamp(end)})
    return values


def controls(*, page=None):
    """Show native editor controls, or defer to the shell in a hosted frame."""
    config = os.getenv("CONSTELLATION_INSIGHTS_DEV_CONFIG")
    if not config:
        from .. import state

        if page is None or state():
            return None
        return _together(
            {
                "window": mo.ui.dropdown(
                    list(page.windows or (page.window,)),
                    value=page.window,
                    label="Window",
                )
            }
        )
    inputs = {}
    for choice in load_app(config).choices:
        if choice.calendar:
            inputs[choice.key] = time_range(
                start=choice.calendar.start,
                end=choice.calendar.end,
                options=choice.options,
                default=choice.default,
                label=choice.label,
            )
        else:
            inputs[choice.key] = mo.ui.dropdown(
                list(choice.options), value=choice.default, label=choice.label
            )
    return _together(inputs) if inputs else None
