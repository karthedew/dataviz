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
    app_title="Volcanology · Constellation Insights",
)


@app.cell
def _():
    import marimo as mo

    from constellation_insights.science import volcanology
    from constellation_insights.storage.live import watch_snapshots
    from constellation_insights.ui import plots
    from constellation_insights.ui.studio import studio_views

    return mo, plots, studio_views, volcanology, watch_snapshots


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
def _(atlas, mo, volcanology):
    catalog = volcanology.sites(atlas)
    _names = {s["name"]: s["id"] for s in catalog}
    volcano = mo.ui.dropdown(
        _names or {"No volcano catalog": None},
        value=next(
            (k for k, v in _names.items() if v == "kilauea"),
            next(iter(_names), "No volcano catalog"),
        ),
        label="Volcano",
    )
    radius = mo.ui.dropdown([5, 10, 25, 50], value=25, label="Radius (km)")
    mo.hstack([volcano, radius], justify="start")
    return catalog, radius, volcano


@app.cell
def _(atlas, plots, radius, volcano):
    dashboard = plots.volcanology(atlas, volcano.value, radius_km=radius.value)
    dashboard
    return (dashboard,)


@app.cell
def _(atlas, catalog, mo, radius, volcano, volcanology):
    # Ready for further analysis in the editor, independent of the browser clock.
    mo.stop(not catalog)
    summit = next(s for s in catalog if s["id"] == volcano.value)
    thermal = volcanology.nearby(
        atlas.volcano_observations("fire"), summit, radius.value
    )
    earthquakes = volcanology.nearby(
        atlas.volcano_observations("earthquake"), summit, radius.value
    )
    _notices = atlas.volcano_reports()
    reports = _notices.isel(report=_notices.volcano == volcano.value)
    _times = atlas.read("orbits").time.values

    def _week(ds):
        return ds.isel(
            {ds.time.dims[0]: (ds.time >= _times[0]) & (ds.time <= _times[-1])}
        )

    if not atlas.period:
        thermal, earthquakes, reports = map(_week, (thermal, earthquakes, reports))
    return earthquakes, reports, summit, thermal


@app.cell
def _(dashboard, studio_views):
    observations_view, briefing, bulletin = studio_views(dashboard)
    presentation = briefing  # Keep existing Python consumers compatible.
    return briefing, bulletin, observations_view, presentation


if __name__ == "__main__":
    app.run()
