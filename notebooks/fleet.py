import marimo

__generated_with = "0.25.2"
app = marimo.App(width="full", app_title="Satellite fleet")


@app.cell
def _():
    import json
    from pathlib import Path

    import marimo as mo

    import constellation_insights as ci

    _source = Path(__file__).resolve().parents[1] / "data" / "orbits.json"
    fleet = json.loads(_source.read_bytes())["satellites"]
    return ci, fleet, mo


@app.cell
def _(fleet, mo):
    satellite = mo.ui.dropdown(
        [item["name"] for item in fleet], value=fleet[0]["name"], label="Satellite"
    )
    satellite
    return (satellite,)


@app.cell
def _(ci, fleet, mo, satellite):
    _body = next(item for item in fleet if item["name"] == satellite.value)
    _mission = _body["mission"]
    ci.ui.dashboard(
        _body["name"],
        mo.md("### Instruments"),
        mo.vstack(
            [
                mo.md(
                    f"**{sensor['code']}** · {sensor['name']}  \n{sensor['description']}"
                )
                for sensor in _mission["instruments"]
            ]
        ),
        summary=_mission["summary"],
        metrics={
            "Constellation": _body["group"],
            "Agency": _body["agency"],
            "Instruments": len(_mission["instruments"]),
        },
        status="Satellite fleet · Bundled catalog",
    )
    return  # noqa: PLR1711


if __name__ == "__main__":
    app.run()
