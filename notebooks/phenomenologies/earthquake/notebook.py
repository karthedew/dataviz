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
app = marimo.App(width="full", app_title="Earthquakes")


@app.cell
def _():
    import marimo as mo
    import pandas as pd

    import constellation_insights as ci
    from notebooks.phenomenologies.earthquake import catalog
    from notebooks.shared.window import interval

    return catalog, ci, interval, mo, pd


@app.cell
def _(ci):
    controls = ci.ui.controls()
    controls
    return (controls,)


@app.cell
def _(catalog, ci, mo):
    week = catalog.load()
    strong = mo.ui.switch(
        label="Only magnitude 5 or higher",
        value=ci.ui.shared("magnitude", "all", ["all", "5+"]) == "5+",
    )
    return strong, week


@app.cell
def _(catalog, ci, controls, interval, pd, strong, week):
    start, end = map(pd.Timestamp, interval(ci.state(controls)))
    shown = catalog.within(week, start, end, strong=strong.value)
    events = shown.rows
    choices = {"magnitude": "5+" if strong.value else "all"}
    return choices, end, events, shown, start


@app.cell
def _(ci, events):
    earthquake = ci.ui.selection("earthquake", source=events, key="id")
    return (earthquake,)


@app.cell
def _(earthquake):
    chosen_earthquake = earthquake.ui
    return (chosen_earthquake,)


@app.cell
def _(ci, end, events, shown, start):
    epicenters = ci.ui.points(
        events,
        id="epicenters",
        title="Earthquake epicenters",
        key="id",
        value="value",
        unit="M",
        label="Event",
        color="#61dfb6",
        symbol="ring",
        coverage=[(start, end)],
        source="USGS · Offline sample",
        description=shown.description,
    )
    earth = ci.ui.atlas(
        "globe",
        [epicenters],
        id="earthquake-observations",
        center=(20, -160),
        window=(start, end),
        trail_hours=24,
        height=640,
    )
    return (earth,)


@app.cell
def _(ci, earthquake, events):
    facts = ci.ui.details(
        events,
        selection=earthquake,
        title="Event",
        summary="Summary",
        columns=["Magnitude", "Depth (km)", "Occurred (UTC)"],
        secondary=["USGS event", "Latitude (°)", "Longitude (°)", "Source URL"],
        layout="compact",
    )
    event_table = ci.ui.table(
        events.sort_values("time", ascending=False),
        selection=earthquake,
        columns=["Magnitude", "Location", "Occurred (UTC)"],
        page_size=10,
    )
    magnitude = ci.ui.time_series(
        events,
        value="value",
        label="Earthquake magnitude",
        unit="M",
        marker=earthquake.field("time"),
    )
    depth = ci.ui.time_series(
        events,
        value="depth_km",
        label="Earthquake depth",
        unit="km",
        marker=earthquake.field("time"),
    )
    return depth, event_table, facts, magnitude


@app.cell
def _(catalog, ci, end, events, start):
    summary = catalog.overview(events)
    frequency = ci.ui.hist(
        events, id="magnitude", title="Magnitude distribution", x="value", bin=0.5
    )
    rate = ci.ui.time_series(
        catalog.daily(events, start, end),
        label="Earthquakes per UTC day",
        unit="events",
    )
    return frequency, rate, summary


@app.cell
def _(
    choices,
    ci,
    depth,
    earth,
    earthquake,
    end,
    event_table,
    facts,
    frequency,
    magnitude,
    mo,
    rate,
    shown,
    start,
    strong,
    summary,
):
    observations_view = ci.ui.study(
        "Earthquakes",
        ci.ui.workspace(
            areas={
                "map": ci.ui.link(
                    earth, selection=earthquake, layer="epicenters", focus=True
                ),
                "details": mo.vstack(
                    [
                        strong,
                        summary,
                        mo.md("### Selected earthquake"),
                        facts,
                        mo.md("### Event catalog"),
                        event_table,
                    ]
                ),
                "plots": ci.ui.region(
                    ci.ui.grid(
                        ci.ui.row(magnitude, depth, height=250),
                        ci.ui.row(frequency, rate, height=260),
                    ),
                    framed=False,
                ),
                "source": mo.md(
                    f"**USGS · Offline sample.** {shown.description} Counts describe the selected interval; the first and last UTC days can be incomplete."
                ),
            },
            template=["map details", "plots plots", "source source"],
            columns=(3, 1),
            share=choices,
        ),
        subtitle="Magnitude, depth and location across the USGS catalog",
        source=f"USGS · {start:%d %b %Y %H:%M} – {end:%d %b %Y %H:%M} UTC",
        accent="#61dfb6",
    )
    observations_view
    return (observations_view,)


@app.cell
def _(choices, ci, frequency, mo, rate, shown, strong, summary):
    briefing_view = ci.ui.study(
        "Earthquakes · Briefing",
        ci.ui.workspace(
            areas={
                "summary": mo.vstack([strong, summary]),
                "plots": ci.ui.region(
                    ci.ui.grid(ci.ui.row(frequency, rate)), framed=False
                ),
                "source": mo.md(shown.description),
            },
            share=choices,
        ),
        subtitle="The same filtered observations, summarized",
        source="USGS · Offline sample",
        accent="#61dfb6",
    )
    return (briefing_view,)


@app.cell
def _(catalog, choices, ci, events, mo, shown, strong):
    bulletin_view = ci.ui.study(
        "Earthquakes · Bulletin",
        ci.ui.workspace(
            areas={
                "filter": strong,
                "events": catalog.bulletin(events),
                "source": mo.md(shown.description),
            },
            share=choices,
        ),
        subtitle="Event times, depths and original USGS reports",
        source="USGS · Offline sample",
        accent="#61dfb6",
    )
    return (bulletin_view,)


@app.cell
def _(catalog, choices, ci, events, mo, shown, strong):
    story_view = ci.ui.study(
        "Earthquake activity",
        ci.ui.workspace(
            areas={
                "filter": strong,
                **{
                    f"chapter{n}": output
                    for n, output in enumerate(catalog.story(events))
                },
                "source": mo.md(shown.description),
            },
            share=choices,
        ),
        subtitle="Daily activity, magnitude thresholds and depth",
        source="USGS · Offline sample",
        accent="#61dfb6",
    )
    return (story_view,)


if __name__ == "__main__":
    app.run()
