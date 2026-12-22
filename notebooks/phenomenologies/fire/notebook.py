# /// script
# requires-python = ">=3.14,<3.15"
#
# [tool.marimo-studio]
# default = "observations"
# view_root = "views"
# ///

import marimo

__generated_with = "0.25.2"
app = marimo.App(width="full", app_title="Fire & Thermal Anomalies")


@app.cell
def _():
    from pathlib import Path

    import marimo as mo

    import constellation_insights as ci
    from notebooks.phenomenologies.fire import detections as fire
    from notebooks.shared import publication

    project = ci.project(
        Path(__file__).resolve().parents[3], fixtures=publication.atlas() is None
    )
    origin = "Offline sample" if project.fixtures else "Published detections"
    return ci, fire, mo, origin, project


@app.cell
def _(ci, project):
    spec = project.pages["fire"]
    controls = ci.ui.controls(page=spec)
    controls
    return controls, spec


@app.cell
def _(ci, controls, fire, project):
    page = fire.load(project, ci.state(controls))
    return (page,)


@app.cell
def _(page):
    detections = page.read("detections")
    view = page.show()
    return detections, view


@app.cell
def _(detections, origin):
    anomalies = detections.rows.copy()
    # FIRMS samples do not expose a provider ID. The observation's platform,
    # acquisition time and exact coordinates identify it across windows and sorting.
    anomalies["anomaly_id"] = [
        f"{row.platform}/{row.time.isoformat()}/{row.lat}/{row.lon}"
        for row in anomalies.itertuples()
    ]
    anomalies["Location"] = [
        f"{abs(row.lat):.5f}° {'N' if row.lat >= 0 else 'S'}, "
        f"{abs(row.lon):.5f}° {'E' if row.lon >= 0 else 'W'}"
        for row in anomalies.itertuples()
    ]
    anomalies["Observed (UTC)"] = anomalies.time
    anomalies["Latitude (°)"] = anomalies.lat
    anomalies["Longitude (°)"] = anomalies.lon
    anomalies["FRP (MW)"] = anomalies.frp
    anomalies["Platform"] = anomalies.platform
    anomalies["Instrument"] = [
        row.label.partition(" · ")[0].removeprefix(f"{row.platform} ")
        for row in anomalies.itertuples()
    ]
    anomalies["Confidence"] = anomalies.label.map(
        lambda label: label.partition(" · ")[2].removesuffix(" confidence")
    )
    anomalies["Source"] = f"NASA FIRMS · {origin}"
    return (anomalies,)


@app.cell
def _(anomalies, ci):
    anomaly = ci.ui.selection("anomaly", source=anomalies, key="anomaly_id")
    return (anomaly,)


@app.cell
def _(anomaly):
    chosen_anomaly = anomaly.ui
    return (chosen_anomaly,)


@app.cell
def _(anomalies, ci, detections, origin, spec):
    # The globe uses the same selected detections as the metrics and histogram.
    detection_layer = ci.ui.points(
        anomalies,
        id="detections",
        title="Fire detections",
        key="anomaly_id",
        value="frp",
        unit=detections.units["frp"],
        label="label",
        color=spec.accent,
        source=origin,
        description=detections.description,
    )
    fire_map = ci.ui.atlas(
        "globe",
        [detection_layer],
        id="observations",
        # A global overview uses the globe's fitted camera. Automatic data bounds
        # are map zoom levels and shrink worldwide detections to a distant globe.
        center=(4, 22),
        window=(detections.start, detections.end),
        trail_hours=24,
        height=520,
    )
    return detection_layer, fire_map


@app.cell
def _(anomalies, anomaly, ci):
    anomaly_details = ci.ui.details(
        anomalies,
        selection=anomaly,
        columns=[
            "Location",
            "Observed (UTC)",
            "FRP (MW)",
            "Confidence",
            "Latitude (°)",
            "Longitude (°)",
            "Platform",
            "Instrument",
            "Source",
        ],
    )
    return (anomaly_details,)


@app.cell
def _(anomaly, anomaly_details, ci, detections, fire_map, mo, origin, spec, view):
    _metrics = mo.Html(
        '<div class="ci-study-metrics">'
        + "".join(mo.as_html(metric).text for metric in vars(view.metrics).values())
        + "</div>"
    )
    _rail = mo.vstack(
        [
            mo.md("### Sample overview"),
            _metrics,
            mo.md("### Selected anomaly"),
            anomaly_details,
            mo.md("### Source and coverage"),
            mo.md(detections.description),
            mo.md(" ".join(spec.caveats)),
        ],
        gap=0.75,
    )
    _workspace = ci.ui.workspace(
        main=ci.ui.link(fire_map, selection=anomaly, layer="detections", focus=True),
        right=_rail,
        grid=ci.ui.grid(ci.ui.row(view.panels.distribution, height=260)),
    )
    observations_view = ci.ui.study(
        spec.title,
        _workspace,
        subtitle=spec.summary,
        source=(
            f"{origin} · {detections.start:%d %b %Y %H:%M} – "
            f"{detections.end:%d %b %Y %H:%M} UTC"
        ),
        accent=spec.accent,
        icon="flame",
    )
    observations_view
    return (observations_view,)


if __name__ == "__main__":
    app.run()
