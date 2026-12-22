# /// script
# requires-python = ">=3.14,<3.15"
#
# [tool.marimo-studio]
# default = "observations"
# view_root = "views"
#
# [tool.marimo.display]
# theme = "dark"
# ///

import marimo

__generated_with = "0.25.2"
app = marimo.App(width="full", app_title="Volcanology")


@app.cell
def _():
    import marimo as mo

    import constellation_insights as ci
    from notebooks.phenomenologies.volcanology import regional
    from notebooks.shared.window import interval

    return ci, interval, mo, regional


@app.cell
def _(ci):
    controls = ci.ui.controls()
    controls
    return (controls,)


@app.cell
def _(ci, mo, regional):
    week = regional.load()
    _ids = [site["id"] for site in week.sites]
    _chosen = ci.ui.shared("volcano", "kilauea", _ids)
    volcano = mo.ui.dropdown(
        {site["name"]: site["id"] for site in week.sites},
        value=next(site["name"] for site in week.sites if site["id"] == _chosen),
        label="Volcano",
    )
    radius = mo.ui.dropdown(
        [5, 10, 25, 50],
        value=int(ci.ui.shared("radius", "25", ["5", "10", "25", "50"])),
        label="Radius (km)",
    )
    return radius, volcano, week


@app.cell
def _(ci, controls, interval, radius, regional, volcano, week):
    local = regional.within(
        week, volcano.value, radius.value, *interval(ci.state(controls))
    )
    readings = local.readings
    reports = local.reports
    choices = {"volcano": volcano.value, "radius": str(radius.value)}
    return choices, local, readings, reports


@app.cell
def _(ci, readings, reports):
    reading = ci.ui.selection("reading", source=readings, key="id")
    notice = ci.ui.selection("notice", source=reports, key="notice_id")
    return notice, reading


@app.cell
def _(notice, reading):
    chosen_reading = reading.ui
    chosen_notice = notice.ui
    return chosen_notice, chosen_reading


@app.cell
def _(ci, local, notice, reading):
    _coverage = [local.coverage] if local.coverage else []
    _thermal = ci.ui.points(
        local.thermal,
        id="thermal",
        title="Thermal detections",
        key="id",
        value="value",
        unit="MW",
        label="Title",
        color="#ff985d",
        source="NASA FIRMS · Offline sample",
    )
    _seismic = ci.ui.points(
        local.earthquakes,
        id="earthquakes",
        title="Earthquakes",
        key="id",
        value="value",
        unit="M",
        label="Title",
        color="#61dfb6",
        symbol="ring",
        source="USGS · Offline sample",
    )
    _notices = ci.ui.points(
        local.reports,
        id="notices",
        title="USGS notices",
        key="notice_id",
        label="Title",
        color="#e2c28d",
        coverage=_coverage,
        source="USGS Volcano Hazards Program · Offline sample",
    )
    _map = ci.ui.atlas(
        "tiles",
        [_thermal, _seismic, _notices],
        id="volcano-observations",
        center=(local.site["lat"], local.site["lon"]),
        zoom={5: 12, 10: 11, 25: 10, 50: 9}[local.radius],
        window=(local.start, local.end),
        trail_hours=24,
        height=640,
        focus=f"{local.site['id']}/{local.radius}",
    )
    _map = ci.ui.link(_map, selection=reading, layer="thermal", focus=True)
    _map = ci.ui.link(_map, selection=reading, layer="earthquakes", focus=True)
    volcano_map = ci.ui.link(_map, selection=notice, layer="notices", focus=True)
    return (volcano_map,)


@app.cell
def _(ci, notice, reading, readings, reports):
    reading_details = ci.ui.details(
        readings,
        selection=reading,
        title="Title",
        summary="Summary",
        columns=["Observed (UTC)", "Distance (km)", "Depth (km)"],
        secondary=["Location", "Latitude (°)", "Longitude (°)", "Source"],
        layout="compact",
    )
    notice_details = ci.ui.details(
        reports,
        selection=notice,
        title="Title",
        subtitle="Report type",
        summary="Summary",
        columns=["Published (UTC)", "Alert level", "Aviation color", "Scope"],
        secondary=["Source URL"],
        layout="compact",
    )
    reading_table = ci.ui.table(
        readings.sort_values("time", ascending=False),
        selection=reading,
        columns=["Kind", "Reading", "Distance (km)", "Observed (UTC)"],
        page_size=8,
    )
    notice_table = ci.ui.table(
        reports.sort_values("time", ascending=False),
        selection=notice,
        columns=["Title", "Published (UTC)"],
        page_size=8,
    )
    return notice_details, notice_table, reading_details, reading_table


@app.cell
def _(ci, local, reading):
    thermal_plot = ci.ui.time_series(
        local.thermal,
        value="value",
        label="Thermal detections · fire radiative power",
        unit="MW",
        marker=reading.field("time"),
    )
    seismic_plot = ci.ui.time_series(
        local.earthquakes,
        value="value",
        label="Nearby earthquake magnitude",
        unit="M",
        marker=reading.field("time"),
    )
    return seismic_plot, thermal_plot


@app.cell
def _(local, mo, radius, regional, volcano, week):
    inputs = mo.hstack([volcano, radius], justify="start")
    summary = regional.overview(local)
    sources = mo.vstack(
        [
            mo.md(f"**USGS notices.** {week.description}"),
            mo.md(
                f"**Thermal observations.** {week.thermal.attrs['description']} A sampled satellite pass is not continuous monitoring."
            ),
            mo.md(
                f"**Earthquakes.** {week.earthquakes.attrs['description']} Distance is horizontal great-circle distance from the catalog summit, independent of earthquake depth."
            ),
        ]
    )
    return inputs, sources, summary


@app.cell
def _(
    choices,
    ci,
    inputs,
    local,
    mo,
    notice_details,
    notice_table,
    reading_details,
    reading_table,
    seismic_plot,
    sources,
    summary,
    thermal_plot,
    volcano_map,
):
    observations_view = ci.ui.study(
        "Volcanology",
        ci.ui.workspace(
            areas={
                "inputs": inputs,
                "map": volcano_map,
                "details": mo.vstack(
                    [
                        summary,
                        mo.md("### Selected observation"),
                        reading_details,
                        mo.md("### Selected notice"),
                        notice_details,
                    ]
                ),
                "plots": ci.ui.region(
                    ci.ui.grid(ci.ui.row(thermal_plot, seismic_plot, height=260)),
                    framed=False,
                ),
                "catalogs": ci.ui.region(
                    ci.ui.grid(
                        ci.ui.row(
                            mo.vstack(
                                [
                                    mo.md("### Observations near the summit"),
                                    reading_table,
                                ]
                            ),
                            mo.vstack([mo.md("### Published notices"), notice_table]),
                            height=320,
                        )
                    ),
                    framed=False,
                ),
                "sources": sources,
            },
            template=[
                "inputs inputs",
                "map details",
                "plots plots",
                "catalogs catalogs",
                "sources sources",
            ],
            columns=(3, 1),
            share=choices,
        ),
        subtitle="Thermal detections, earthquakes and observatory notices near a summit",
        source=f"Offline sample · {local.start:%d %b %Y %H:%M} – {local.end:%d %b %Y %H:%M} UTC",
        accent="#e2c28d",
    )
    observations_view
    return (observations_view,)


@app.cell
def _(
    choices, ci, inputs, local, regional, seismic_plot, sources, summary, thermal_plot
):
    briefing_view = ci.ui.study(
        "Volcanology · Briefing",
        ci.ui.workspace(
            areas={
                "inputs": inputs,
                "summary": summary,
                "plots": ci.ui.region(
                    ci.ui.grid(ci.ui.row(thermal_plot, seismic_plot)), framed=False
                ),
                "notices": regional.bulletin(local.reports),
                "sources": sources,
            },
            share=choices,
        ),
        subtitle="Regional observations and published updates",
        source="Offline sample · NASA FIRMS and USGS",
        accent="#e2c28d",
    )
    return (briefing_view,)


@app.cell
def _(choices, ci, inputs, local, regional, sources, summary):
    bulletin_view = ci.ui.study(
        "Volcanology · Bulletin",
        ci.ui.workspace(
            areas={
                "inputs": inputs,
                "summary": summary,
                "notices": regional.bulletin(local.reports),
                "sources": sources,
            },
            share=choices,
        ),
        subtitle="Observatory notices ordered by publication time",
        source="USGS Volcano Hazards Program · Offline sample",
        accent="#e2c28d",
    )
    return (bulletin_view,)


if __name__ == "__main__":
    app.run()
