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
    measured_kp = _solar.get("kp")
    weekly_kp = _solar.get("kp_forecast")
    three_hour_kp = _solar.get("kp_3h")
    kp_outlook = _solar.get("kp_outlook")
    return (
        flares,
        forecast,
        kp_outlook,
        measured_kp,
        sunspot_regions,
        three_hour_kp,
        weekly_kp,
    )


@app.cell
def _(atlas):
    _wind = atlas.solar_wind()
    solar_wind = _wind.get("solar_wind")
    imf_bz = _wind.get("imf_bz")
    return imf_bz, solar_wind


@app.cell
def _(plots, readings):
    subset = readings.value >= (
        readings.value.quantile(0.90) if readings.sizes["obs"] else 0
    )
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
    observations_view, briefing, bulletin = studio_views(dashboard)
    presentation = briefing  # Keep existing Python consumers compatible.
    return briefing, bulletin, observations_view, presentation


if __name__ == "__main__":
    app.run()
