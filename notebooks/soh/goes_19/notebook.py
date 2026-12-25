# /// script
# requires-python = ">=3.14,<3.15"
# ///

import marimo

__generated_with = "0.25.2"
app = marimo.App(width="full", app_title="State of Health")


@app.cell
def _():
    import constellation_insights as ci
    from notebooks.shared import health
    from notebooks.shared.window import interval
    from notebooks.soh import data

    return ci, data, health, interval


@app.cell
def _(ci):
    controls = ci.ui.controls()
    controls
    return (controls,)


@app.cell
def _(ci, controls, data, interval):
    satellite = ci.satellite()
    period = interval(ci.state(controls))
    track = data.track(data.ROOT, satellite.id, *period)
    readings = data.readings(data.ROOT, satellite.id, *period)
    return readings, track


@app.cell
def _(ci, health, readings, track):
    health_view = ci.ui.grid(
        ci.ui.row(
            health.position(track, "lon", label="Longitude", unit="°E"),
            health.position(track, "altitude_km", label="Altitude", unit="km"),
        ),
        ci.ui.row(
            health.chart(
                readings, "XRS circuit board 1 temperature", instrument="EXIS"
            ),
            health.chart(readings, "Solar array current, channels 1-4"),
            health.words(readings, "XRS operating mode", instrument="EXIS"),
        ),
        ci.ui.row(
            health.chart(readings, "Planck coefficient fk1, band 13", instrument="ABI"),
            height=360,
        ),
    )
    health_view
    return (health_view,)


if __name__ == "__main__":
    app.run()
