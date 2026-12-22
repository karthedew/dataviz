# /// script
# requires-python = ">=3.14,<3.15"
#
# [tool.marimo-studio]
# default = "observations"
# ///

import marimo

__generated_with = "0.25.2"
app = marimo.App(
    css_file="orbital.css", width="full", app_title="Lightning · Constellation Insights"
)


@app.cell
def _():
    from constellation_insights.storage.live import watch_snapshots
    from constellation_insights.ui import plots
    from constellation_insights.ui.studio import studio_views

    return plots, studio_views, watch_snapshots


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
def _(atlas):
    study = "lightning"
    readings = atlas.study(study)
    return readings, study


@app.cell
def _(plots, readings):
    subset = readings.value >= (
        readings.value.quantile(0.90) if readings.sizes["obs"] else 0
    )
    limit = plots.subset_switch("Top 10% by radiant energy", subset)
    limit
    return limit, subset


@app.cell
def _(atlas, limit, plots, readings, study, subset):
    observations = readings.isel(obs=subset) if limit.value else readings
    dashboard = plots.dashboard(atlas, study, observations, prefer_weekly=limit.value)
    dashboard
    return dashboard, observations


@app.cell
def _(dashboard, studio_views):
    observations_view, briefing, bulletin = studio_views(dashboard)
    presentation = briefing  # Keep existing Python consumers compatible.
    return briefing, bulletin, observations_view, presentation


if __name__ == "__main__":
    app.run()
