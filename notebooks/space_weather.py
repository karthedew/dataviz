# /// script
# requires-python = ">=3.14,<3.15"
#
# [tool.marimo-studio]
# default = "observations"
# ///

import marimo

__generated_with = "0.25.2"
app = marimo.App(
    css_file="orbital.css",
    width="full",
    app_title="Space weather · Constellation Insights",
)


@app.cell
def _():
    from dataviz import plots
    from dataviz.live import watch_snapshots
    from dataviz.studio import studio_views

    return plots, studio_views, watch_snapshots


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
    study = "space_weather"
    readings = atlas.study(study)
    return readings, study


@app.cell
def _(atlas):
    # The event catalog and issue-dated forecast are independent of the XRS filter.
    _solar = atlas.solar() or {}
    flares = _solar.get("flares")
    sunspot_regions = _solar.get("regions")
    forecast = _solar.get("forecast")
    return flares, forecast, sunspot_regions


@app.cell
def _(plots, readings):
    subset = readings.value >= readings.value.quantile(0.90)
    limit = plots.subset_switch("Only the top 10% of sampled X-ray flux peaks", subset)
    limit
    return limit, subset


@app.cell
def _(atlas, limit, plots, readings, study, subset):
    observations = readings.isel(obs=subset) if limit.value else readings
    dashboard = plots.dashboard(atlas, study, observations)
    dashboard
    return dashboard, observations


@app.cell
def _(dashboard, studio_views):
    observations_view, presentation, bulletin = studio_views(dashboard)
    return bulletin, observations_view, presentation


if __name__ == "__main__":
    app.run()
