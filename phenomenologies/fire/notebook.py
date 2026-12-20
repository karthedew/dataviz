import marimo

__generated_with = "0.25.2"
app = marimo.App(width="full", app_title="Fire & Thermal Anomalies")


@app.cell
def _():
    from pathlib import Path

    import constellation_insights as ci

    project = ci.project(Path(__file__).resolve().parents[2], fixtures=True)
    return ci, project


@app.cell
def _(ci, project):
    spec = project.pages["fire"]
    controls = ci.ui.controls(page=spec)
    controls
    return controls, spec


@app.cell
def _(ci, controls, project, spec):
    page = project.page(spec.id, state=ci.state(controls))
    view = page.show()
    view
    return page, view


if __name__ == "__main__":
    app.run()
