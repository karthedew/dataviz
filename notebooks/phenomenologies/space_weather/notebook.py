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
app = marimo.App(width="full", app_title="Space Weather")


@app.cell
def _():
    import marimo as mo

    import constellation_insights as ci
    from notebooks.phenomenologies.space_weather import activity, data, solar
    from notebooks.shared.window import interval

    return activity, ci, data, interval, mo, solar


@app.cell
def _(ci):
    controls = ci.ui.controls()
    controls
    return (controls,)


@app.cell
def _(data):
    week = data.load()
    return (week,)


@app.cell
def _(ci, controls, data, interval, solar, week):
    # Flares count when they peak inside the application's UTC range.
    shown = data.within(week, *interval(ci.state(controls)))
    flares = solar.catalog(shown.flares)
    return flares, shown


@app.cell
def _(ci, flares, week):
    # A flare ID names the same event only in the same catalog, so a link carries its
    # revision and reports the flare unavailable once the catalog changes.
    flare = ci.ui.selection("flare", source=flares, key="id", version=week.revision)
    return (flare,)


@app.cell
def _(flare):
    # The linked views write each choice into this control. Marimo reruns the
    # cells that read a control only when a cell holds it by name.
    chosen = flare.ui
    return (chosen,)


@app.cell
def _(ci):
    # Filter in the X-ray chart narrows the catalog to flares that peak in the range.
    span = ci.ui.interval("span")
    return (span,)


@app.cell
def _(span):
    # Held for the same reason as the flare.
    applied = span.ui
    return (applied,)


@app.cell
def _(activity, ci, flare, flares, mo, shown, solar, span, week):
    # The disk draws only flares with a reported position. The others stay in the
    # catalog, and the disk counts them.
    _disk = ci.ui.solar_disk(flares, selection=flare, replay=solar.replay(shown))
    # The region is the one each flare's record names, never the nearest one.
    _selected = mo.vstack(
        [
            solar.flare_details(shown.flares, selection=flare),
            mo.md("---"),
            # The key is the flare's ID, not the group's, so the card leaves it out.
            solar.sunspot_details(shown.flares, week.regions, selection=flare),
        ],
        gap=0.5,
    )
    _catalog = mo.vstack(
        [
            mo.md(f"#### Flares · {len(flares)} in this time range"),
            ci.ui.table(
                flares,
                selection=flare,
                columns=["Class", "Peak (UTC)", "Region"],
                filter=span,
                time="peak",
                page_size=None,
            ),
        ]
    )
    if shown.flux.empty:
        _flux = mo.md("No X-ray flux samples in this time range.")
    else:
        # Each sample is the highest one-minute reading of its 15-minute interval.
        _flux = ci.ui.time_series(
            shown.flux,
            label=f"{week.instrument} 0.1–0.8 nm, 15-min maxima",
            unit="µW/m²",
            marker=flare.field("peak"),
            brush=span,
            tolerance="15min",
        )
    observations_view = ci.ui.study(
        "Space weather",
        ci.ui.workspace(
            areas={
                "forecast": ci.ui.region(solar.forecast(shown), framed=False),
                "geomagnetic": solar.geomagnetic(shown),
                "main": ci.ui.region(
                    _disk, framed=False, min_height=880, compact_min_height=620
                ),
                "sidebar": ci.ui.region(
                    mo.vstack([_selected, mo.md("---"), _catalog], gap=0.5)
                ),
                "activity": ci.ui.region(activity.view(shown), framed=False),
                "plots": ci.ui.region(
                    ci.ui.grid(ci.ui.row(_flux, height=260)), framed=False
                ),
            },
            template=[
                "forecast forecast",
                "geomagnetic geomagnetic",
                "main sidebar",
                "activity activity",
                "plots plots",
            ],
            columns=(3, 1),
        ),
        subtitle="Solar flares, sunspot groups and X-ray flux",
        source=f"NOAA SWPC · {week.instrument}",
        accent="#ffc361",
        icon="sun",
    )
    observations_view
    return (observations_view,)


if __name__ == "__main__":
    app.run()
