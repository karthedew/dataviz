"""Render controls from validated state, without depending on an HTTP framework."""

import json
from html import escape
from urllib.parse import urlencode

from ..notebook_state.time_range import duration, stamp


def control_panel(app, state):
    """Return shared controls and the interval for any time-aware host."""
    controls = []
    interval = None
    for choice in app.choices:
        if choice.calendar:
            interval = choice.calendar.interval(dict(state.values))
            settings = {
                "bounds": [stamp(choice.calendar.start), stamp(choice.calendar.end)],
                "period": [stamp(t) for t in interval],
                "presets": {
                    v: duration(v).total_seconds() / 3600 for v in choice.options
                },
                "persist": choice.persist,
                "other": urlencode(
                    [
                        (k, v)
                        for k, v in state.values
                        if k not in {"from", "to", "window"}
                    ]
                ),
                "label": choice.label,
            }
            if app.shell == "atlas":
                settings["maxDays"] = 30
            controls.append(
                f'<div class="ci-time-picker" data-calendar="{escape(json.dumps(settings))}"></div>'
            )
            continue
        links = []
        for option in choice.options:
            target = app.select(state, choice.key, option)
            selected = ' aria-current="true"' if target == state else ""
            if choice.persist:
                links.append(
                    f'<form method="post" action="preferences/{choice.key}/{escape(target.query(shared=True))}">'
                    f'<button type="submit"{selected}>{escape(option)}</button></form>'
                )
            else:
                links.append(
                    f'<a href="{escape(target.query(shared=True))}"{selected}>{escape(option)}</a>'
                )
        controls.append(
            f'<div class="control"><span>{escape(choice.label)}</span>{"".join(links)}</div>'
        )
    return "".join(controls), interval
