# /// script
# requires-python = ">=3.14,<3.15"
#
# [tool.marimo-studio]
# default = "dashboard"
# ///

import marimo

__generated_with = "0.25.2"
app = marimo.App(
    css_file="orbital.css", width="full", app_title="Earthquakes · Orbital"
)


@app.cell
def _():
    from dataviz import plots
    from dataviz.live import watch_snapshots

    return watch_snapshots, plots


@app.cell
def _(watch_snapshots):
    read_snapshot, refresh = watch_snapshots()
    refresh
    return read_snapshot, refresh


@app.cell
def _(read_snapshot):
    atlas = read_snapshot()
    return (atlas,)


@app.cell
def _(atlas):
    study = "earthquake"
    readings = atlas.study(study)
    return readings, study


@app.cell
def _(plots, readings):
    subset = readings.value >= 5.0
    limit = plots.subset_switch("Only earthquakes of magnitude 5 or higher", subset)
    limit
    return limit, subset


@app.cell
def _(atlas, limit, plots, readings, study, subset):
    observations = readings.isel(obs=subset) if limit.value else readings
    dashboard = plots.dashboard(atlas, study, observations)
    dashboard
    return dashboard, observations


@app.cell
def _(dashboard, plots):
    # Both Studio views consume the same event selection.
    story = plots.story(dashboard)
    return (story,)


if __name__ == "__main__":
    app.run()
