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
    app_title="Constellation Insights · Observations",
)


@app.cell
def _():
    import marimo as mo

    from constellation_insights.config.catalog import STUDIES
    from constellation_insights.storage.live import watch_snapshots
    from constellation_insights.ui import plots
    from constellation_insights.ui.studio import studio_views

    return STUDIES, mo, plots, studio_views, watch_snapshots


@app.cell
def _(STUDIES, mo):
    study_key = mo.cli_args().get("study") or next(iter(STUDIES))
    return (study_key,)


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
def _(atlas, plots, study_key):
    sources = atlas.sources(study_key)
    observations = sources[f"observations/{study_key}"]
    dashboard = plots.dashboard(atlas, study_key, observations)
    dashboard
    return dashboard, observations, sources


@app.cell
def _(dashboard, studio_views):
    observations_view, briefing, bulletin = studio_views(dashboard)
    presentation = briefing  # Keep existing Python consumers compatible.
    return briefing, bulletin, observations_view, presentation


if __name__ == "__main__":
    app.run()
