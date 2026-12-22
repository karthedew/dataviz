# /// script
# requires-python = ">=3.14,<3.15"
#
# [tool.marimo-studio]
# default = "atlas"
# ///

import marimo

__generated_with = "0.25.2"
app = marimo.App(
    css_file="orbital.css",
    width="full",
    app_title="Constellation Insights · Constellation view",
)


@app.cell
def _():
    from constellation_insights.storage.live import watch_snapshots
    from constellation_insights.ui import plots

    return watch_snapshots, plots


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
def _(atlas, plots):
    overview = plots.overview(atlas)
    overview
    return (overview,)


if __name__ == "__main__":
    app.run()
