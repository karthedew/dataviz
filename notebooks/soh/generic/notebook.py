# /// script
# requires-python = ">=3.14,<3.15"
# ///

import marimo

__generated_with = "0.25.2"
app = marimo.App(
    css_file="../../orbital.css",
    width="full",
    app_title="Constellation Insights · State of Health",
)


@app.cell
def _():
    import marimo as mo

    from constellation_insights.storage.live import watch_snapshots
    from constellation_insights.ui import plots

    return mo, plots, watch_snapshots


@app.cell
def _(mo):
    # Marimo reads `-- --body 60133` as a number. Body IDs are text.
    body_id = str(mo.cli_args().get("body") or "60133")
    return (body_id,)


@app.cell
def _(watch_snapshots):
    read_snapshot, refresh = watch_snapshots(ranges=True)
    refresh
    return read_snapshot, refresh


@app.cell
def _(read_snapshot):
    atlas = read_snapshot()
    return (atlas,)


@app.cell
def _():
    soh_data = None
    return (soh_data,)


@app.cell
def _(atlas, body_id, plots, soh_data):
    dashboard = plots.soh(atlas, body_id, data=soh_data)
    dashboard
    return (dashboard,)


if __name__ == "__main__":
    app.run()
