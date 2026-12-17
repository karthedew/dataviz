"""One dependency for reactive marimo dashboards, with no provider requests."""

import os

import marimo as mo

from .store import Atlas, repository


def watch_snapshots():
    """Only invalidate downstream cells after a new Icechunk publication."""
    if os.getenv("DATAVIZ_SNAPSHOT") or not mo.running_in_notebook():
        return Atlas, mo.Html("")

    repo = repository()
    initial = Atlas(repo)
    current, update = mo.state(initial)
    last = initial.snapshot

    def check(_):
        nonlocal last
        snapshot = repo.lookup_branch("main")
        if last != snapshot:
            update(Atlas(repo, snapshot=snapshot))
            last = snapshot

    refresh = mo.ui.refresh(
        options=["1m", "5m", "15m"],
        default_interval="1m",
        label="Check for new data",
        on_change=check,
    )
    return current, refresh
