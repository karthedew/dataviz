"""One dependency for reactive marimo dashboards, with no provider requests."""

import os
from datetime import timedelta

import marimo as mo

from .history import MAX_SPAN, RangeAtlas, publications, slices, utc
from .store import Atlas, repository, weeks


def watch_snapshots(*, ranges=False):
    """Only invalidate downstream cells after a new Icechunk publication."""
    if os.getenv("CONSTELLATION_INSIGHTS_SNAPSHOT") or not mo.running_in_notebook():
        return Atlas, mo.Html("")

    repo = repository()
    initial = Atlas(repo)
    initial.publication["following"] = True
    current, update = mo.state(initial)
    last = initial.snapshot
    pinned = False

    def choose(snapshot):
        nonlocal pinned, last
        pinned = bool(snapshot)
        last = snapshot or repo.lookup_branch("main")
        selected = Atlas(repo, snapshot=last)
        selected.publication["following"] = not pinned
        update(selected)

    def check(_):
        if pinned:
            return
        snapshot = repo.lookup_branch("main")
        if last != snapshot:
            choose(None)

    refresh = mo.ui.refresh(
        options=["15s", "30s", "1m", "5m", "15m"],
        default_interval="1m",
        label="Check for new data",
        on_change=check,
    )
    if ranges:
        stop = utc(initial.publication["end"])

        def bounds(dates):
            start = utc(str(dates[0]))
            end = utc(str(dates[1])) + timedelta(days=1)
            latest = Atlas(repo)
            return publications(latest), start, min(end, utc(latest.publication["end"]))

        def validate(dates):
            if not dates:
                return "Select both dates."
            try:
                slices(*bounds(dates))
            except ValueError as error:
                return str(error)

        def select(dates):
            nonlocal pinned
            if not dates:
                return
            selection = RangeAtlas(repo, *bounds(dates))
            pinned = True
            update(selection)

        calendar = mo.ui.form(
            mo.ui.date_range(
                start=min(map(utc, publications(initial))).date() - timedelta(days=7),
                stop=stop.date(),
                value=(stop.date() - timedelta(days=6), stop.date()),
                label=f"Historic · up to {MAX_SPAN.days} UTC days",
            ),
            submit_button_label="Apply range",
            validate=validate,
            on_change=select,
        )
        live = mo.ui.button(label="Live", on_click=lambda _: choose(None))
        return current, mo.hstack([live, refresh, calendar], justify="start", wrap=True)

    choices = {
        f"Through {end[:16].replace('T', ' ')} UTC": pin
        for end, pin in weeks(repo).items()
        if pin != last
    }
    if not choices:
        return current, refresh
    picker = mo.ui.dropdown(
        {"Latest": "", **choices},
        value="Latest",
        label="7-day replay",
        on_change=choose,
    )
    return current, mo.hstack([picker, refresh], justify="start", wrap=True)
