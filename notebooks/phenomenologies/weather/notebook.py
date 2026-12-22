# /// script
# requires-python = ">=3.14,<3.15"
#
# [tool.marimo-studio]
# default = "observations"
# view_root = "views"
# ///

import marimo

__generated_with = "0.25.2"
app = marimo.App(width="full", app_title="Weather")


@app.cell
def _():
    from pathlib import Path

    import marimo as mo

    import constellation_insights as ci
    from notebooks.phenomenologies.weather import reports
    from notebooks.shared.window import interval

    root = Path(__file__).resolve().parents[3]
    return ci, interval, mo, reports, root


@app.cell
def _(ci):
    controls = ci.ui.controls()
    controls
    return (controls,)


@app.cell
def _(ci, controls, interval, reports, root):
    start, end = interval(ci.state(controls), root)
    source, _temperatures = reports.load(root, start, end)
    measured = reports.describe(_temperatures)
    return end, measured, source, start


@app.cell
def _(ci, mo):
    freezing = mo.ui.switch(
        value=ci.ui.shared("temperature_filter", "all", ["all", "freezing"])
        == "freezing",
        label="Only reports below freezing",
    )
    return (freezing,)


@app.cell
def _(freezing, measured, reports):
    observations = (
        measured.loc[measured.value < 0].copy() if freezing.value else measured
    )
    airports = reports.latest(observations)
    return airports, observations


@app.cell
def _(ci, measured):
    report = ci.ui.selection("report", source=measured, key="report_id")
    return (report,)


@app.cell
def _(report):
    chosen_report = report.ui
    return (chosen_report,)


@app.cell
def _(ci, end, observations, report, source, start):
    _layer = ci.ui.points(
        observations,
        id="temperatures",
        title="Airport temperature",
        key="report_id",
        value="value",
        unit="°C",
        label="label",
        color="#59c8ff",
        source=source["agency"],
        description=source["description"],
    )
    weather_map = ci.ui.link(
        ci.ui.atlas(
            "tiles",
            [_layer],
            id="weather-observations",
            center=(24, 0),
            zoom=2,
            window=(start, end),
            trail_hours=3,
            height=650,
        ),
        selection=report,
        layer="temperatures",
        focus=True,
    )
    return (weather_map,)


@app.cell
def _(airports, ci, measured, report):
    airport_table = ci.ui.table(
        airports,
        selection=report,
        columns=["Airport", "Temperature (°C)", "Observed (UTC)"],
        page_size=15,
    )
    report_details = ci.ui.details(
        measured,
        selection=report,
        title="title",
        subtitle="Observed (UTC)",
        summary="summary",
        columns=["Location", "Temperature (°C)"],
        secondary=["Source"],
        layout="compact",
    )
    return airport_table, report_details


@app.cell
def _(chosen_report, ci, measured, mo, observations):
    _selected = measured.loc[measured.report_id == chosen_report.value]
    selection_notice = mo.md("")
    if _selected.empty:
        station_history = mo.md(
            "Select an airport report on the map or in the table to see its temperature history."
        )
    else:
        if chosen_report.value not in set(observations.report_id):
            selection_notice = mo.md(
                "**Outside the current filter.** This selected report is hidden from the map and table. "
                "Its full airport history is still shown below."
            )
        _airport = _selected.iloc[0].label
        _history = measured.loc[measured.label == _airport]
        station_history = ci.ui.time_series(
            _history,
            value="value",
            label=f"{_airport} · Air temperature",
            unit="°C",
            tolerance="4h",
        )
    station_history = ci.ui.result(station_history, selection=chosen_report)
    _median = observations.set_index("time").value.resample("3h").median().reset_index()
    temperature_trend = ci.ui.time_series(
        _median,
        value="value",
        label="Median reported temperature · 3-hour bins",
        unit="°C",
        tolerance="3h",
    )
    return selection_notice, station_history, temperature_trend


@app.cell
def _(ci, observations, reports):
    _groups = reports.comparisons(observations)
    latitude_plot = reports.latitude_plot(_groups)
    cycle_plot = reports.cycle_plot(_groups)
    distribution = ci.ui.hist(
        observations,
        id="temperature-distribution",
        title="Reported temperatures (°C)",
        x="value",
        bin=5,
    )
    story, finding = reports.chapters(observations)
    return cycle_plot, distribution, finding, latitude_plot, story


@app.cell
def _(airports, ci, end, measured, mo, observations, source, start):
    _facts = [
        ci.ui.metric(observations, id="reports", label="Reports", stat="count"),
        ci.ui.metric(airports, id="airports", label="Airports", stat="count"),
        ci.ui.metric(
            observations,
            id="median",
            label="Median temperature",
            stat="median",
            field="value",
            unit="°C",
        ),
    ]
    metrics = mo.Html(
        '<div class="ci-study-metrics" style="--ci-metric-columns:3">'
        + "".join(mo.as_html(fact).text for fact in _facts)
        + "</div>"
    )
    coverage = mo.md(
        f"**[{source['agency']}]({source['source_url']}) · Offline METAR sample.** {source['description']} "
        f"The calendar contains {len(measured):,} sampled reports. Map replay shows a three-hour trail. "
        "The airport table lists the latest report matching the filter; it does not imply current conditions. "
        "Wind, dew point and pressure are not included in this bundled sample."
    )
    source_label = f"Offline sample · {start:%d %b %Y %H:%M} – {end:%d %b %Y %H:%M} UTC"
    return coverage, metrics, source_label


@app.cell
def _(
    airport_table,
    ci,
    coverage,
    cycle_plot,
    distribution,
    freezing,
    latitude_plot,
    metrics,
    mo,
    report_details,
    selection_notice,
    source_label,
    station_history,
    temperature_trend,
    weather_map,
):
    _rail = mo.vstack(
        [
            freezing,
            selection_notice,
            report_details,
            mo.md("### Latest airport reports"),
            airport_table,
        ],
        gap=1,
    )
    _workspace = ci.ui.workspace(
        areas={
            "summary": metrics,
            "earth": ci.ui.region(weather_map, min_height=650),
            "reports": ci.ui.region(_rail, min_height=650),
            "history": ci.ui.grid(
                ci.ui.row(station_history, temperature_trend, height=210)
            ),
            "comparisons": ci.ui.grid(
                ci.ui.row(latitude_plot, cycle_plot, height=360),
                ci.ui.row(distribution, coverage, height=260),
            ),
        },
        template=(
            "summary summary",
            "earth reports",
            "history history",
            "comparisons comparisons",
        ),
        columns=(3, 1),
        share={"temperature_filter": "freezing" if freezing.value else "all"},
    )
    observations_view = ci.ui.study(
        "Weather",
        _workspace,
        subtitle="Airport temperatures · Reports, daily cycles and local context",
        source=source_label,
        accent="#59c8ff",
    )
    observations_view
    return (observations_view,)


@app.cell
def _(
    ci,
    coverage,
    cycle_plot,
    finding,
    freezing,
    latitude_plot,
    metrics,
    mo,
    reports,
    source_label,
    story,
):
    _chapters = [
        reports.bars(
            chapter["title"],
            [bar["label"] for bar in chapter["bins"]],
            [bar["value"] for bar in chapter["bins"]],
            unit=chapter["metric"],
            note=chapter["text"],
        )
        for chapter in story
    ]
    _finding = (
        mo.md("No paired morning and afternoon observations in this range.")
        if finding is None
        else mo.vstack(
            [
                mo.md(
                    f"### {finding['question']}\n\n**{finding['answer']}**\n\n{finding['method']}"
                ),
                reports.bars(
                    "Morning-to-afternoon change",
                    [label for label, _ in finding["bars"]],
                    [value for _, value in finding["bars"]],
                    unit=finding["unit"],
                ),
            ]
        )
    )
    briefing = ci.ui.study(
        "Weather briefing",
        ci.ui.workspace(
            grid=ci.ui.grid(
                ci.ui.row(freezing, height=60),
                ci.ui.row(metrics, height=100),
                ci.ui.row(_finding, latitude_plot, height=370),
                ci.ui.row(cycle_plot, coverage, height=350),
            ),
            share={"temperature_filter": "freezing" if freezing.value else "all"},
        ),
        subtitle="What the selected airport reports reveal",
        source=source_label,
        accent="#59c8ff",
    )
    bulletin = ci.ui.study(
        "Weather bulletin",
        ci.ui.workspace(
            grid=ci.ui.grid(
                ci.ui.row(freezing, height=60),
                ci.ui.row(metrics, height=100),
                *[ci.ui.row(chapter, height=350) for chapter in _chapters],
                ci.ui.row(coverage, height=160),
            ),
            share={"temperature_filter": "freezing" if freezing.value else "all"},
        ),
        subtitle="Sampled temperatures, freezing conditions and airport ranges",
        source=source_label,
        accent="#59c8ff",
    )
    return briefing, bulletin


if __name__ == "__main__":
    app.run()
