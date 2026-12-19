# /// script
# requires-python = ">=3.14,<3.15"
# ///

import marimo

__generated_with = "0.25.2"
app = marimo.App(
    css_file="../orbital.css",
    width="full",
    app_title="Constellation Insights · Suomi NPP · State of Health",
)


@app.cell
def _():
    from constellation_insights import plots
    from constellation_insights.live import watch_snapshots

    return plots, watch_snapshots


@app.cell
def _():
    body_id = "37849"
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
    # The served dashboard can supply this snapshot's cached operational history.
    soh_data = None
    return (soh_data,)


@app.cell
def _(atlas, body_id, plots, soh_data):
    dashboard = plots.soh(atlas, body_id, data=soh_data)
    dashboard
    return (dashboard,)


if __name__ == "__main__":
    app.run()
