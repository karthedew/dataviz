import marimo

__generated_with = "0.25.2"
app = marimo.App(
    width="full", css_file="../orbital.css", app_title="Lightning · Models"
)


@app.cell
def _():
    import json
    import runpy
    import tomllib
    from pathlib import Path

    import marimo as mo
    import pandas as pd

    import constellation_insights as ci
    from constellation_insights.config.application import load_app
    from constellation_insights.storage.store import storm_observations

    _root = Path(__file__).resolve().parents[2]
    project = ci.project(_root, fixtures=True)
    _app = load_app(_root / "constellation-insights.toml")
    calendar = next(c.calendar for c in _app.choices if c.key == "window")
    _algorithm = _root / "algorithms/storm_detection"
    detect = runpy.run_path(str(_algorithm / "compute.py"))["compute"]
    parameters = tomllib.loads((_algorithm / "algorithm.toml").read_text())[
        "parameters"
    ]
    _data = storm_observations(json.loads((_root / "data/storms.json").read_bytes()))
    # A source key for this fixed snapshot, assigned before any subsetting.
    snapshot = _data.assign_coords(flash_id=("obs", range(_data.sizes["obs"])))
    return calendar, ci, detect, mo, parameters, pd, project, snapshot


@app.cell
def _(ci, mo, project):
    controls = ci.ui.controls(page=project.pages["lightning"])
    # Each named choice fully specifies both layers, regardless of the last choice.
    models = {
        "Baseline": {"quantile": None, "radius": 25, "detect_on": "source"},
        "Bright flashes": {"quantile": 0.50, "radius": 25, "detect_on": "source"},
        "Compact clusters": {"quantile": None, "radius": 15, "detect_on": "source"},
        "Bright flash clusters": {
            "quantile": 0.50,
            "radius": 25,
            "detect_on": "active",
        },
        "Top 10% clusters": {"quantile": 0.90, "radius": 25, "detect_on": "active"},
    }
    model = mo.ui.dropdown(
        list(models), value="Baseline", allow_select_none=False, label="Model"
    )
    inspect_all = mo.ui.switch(label="Inspect all source flashes")
    _window = [controls["window"]] if controls is not None else []
    mo.hstack(
        [*_window, model, inspect_all],
        justify="start",
        align="center",
        wrap=True,
        gap=1.5,
    )
    return controls, inspect_all, model, models


@app.cell
def _(calendar, ci, controls, snapshot):
    start, end = calendar.interval(ci.state(controls))
    source = snapshot.isel(
        obs=(snapshot.time >= start.replace(tzinfo=None))
        & (snapshot.time < end.replace(tzinfo=None))
    )
    return end, source, start


@app.cell
def _(detect, parameters, source):
    from functools import cache

    # The cache belongs to this session and interval. A measurement-only
    # switch can reuse the same source detections, including membership.
    @cache
    def screen(quantile):
        if quantile is None or not source.sizes["obs"]:
            return source, None
        cutoff = float(source.value.quantile(quantile))
        return source.isel(obs=source.value >= cutoff), cutoff

    @cache
    def detect_events(radius, quantile):
        inputs, _ = screen(quantile)
        return detect({"flashes": inputs}, {**parameters, "radius_km": radius})

    return detect_events, screen


@app.cell
def _(detect_events, model, models, screen):
    choice = models[model.value]
    _q = choice["quantile"]
    active, cutoff = screen(_q)
    clusters = detect_events(
        choice["radius"], _q if choice["detect_on"] == "active" else None
    )
    return active, choice, clusters, cutoff


@app.cell
def _(active, clusters, pd):
    # Detector source_obs is relative to its input. Join on the original flash_id.
    members = clusters[["flash_id", "storm"]].to_dataframe()
    visible = members.loc[members.flash_id.isin(active.flash_id.values)]
    _counts = visible.storm.value_counts()
    events = pd.DataFrame(
        [
            {
                "event_id": item["id"],
                "Cluster": item["title"],
                "Members": item["flash_count"],
                "Visible": int(_counts.get(item["id"], 0)),
            }
            for item in clusters.attrs["storms"]
        ],
        columns=["event_id", "Cluster", "Members", "Visible"],
    )
    return events, members, visible


@app.cell
def _(mo):
    get_flash, set_flash = mo.state(None)
    return get_flash, set_flash


@app.cell
def _(active, get_flash, inspect_all, mo, set_flash, source):
    _data = source if inspect_all.value else active
    _rows = _data.to_dataframe().reset_index(drop=True)
    _rows["UTC"] = _rows.time.dt.strftime("%H:%M:%S.%f").str[:-3]
    _rows["Energy (fJ)"] = _rows.value
    _rows["Region"] = _rows.storm.str.title()
    _selected = _rows.index[_rows.flash_id == get_flash()].tolist()
    if not _selected and get_flash() is not None:
        set_flash(None)
    measurements = mo.ui.table(
        _rows[["flash_id", "UTC", "Region", "Energy (fJ)"]],
        hidden_columns=["flash_id"],
        selection="single",
        initial_selection=_selected,
        on_change=lambda rows: set_flash(
            None if rows.empty else int(rows.flash_id.iloc[0])
        ),
        page_size=5,
        show_column_summaries=False,
        show_data_types=False,
        label="All source flashes" if inspect_all.value else "Active measurements",
    )
    return (measurements,)


@app.cell
def _(active, events, measurements, members, mo):
    _selected = measurements.value
    _event_id = None
    if _selected.empty:
        detail = mo.md("Select a flash to locate its cluster.")
    else:
        _id = _selected.flash_id.iloc[0]
        _match = members.loc[members.flash_id == _id]
        _in_view = "Active" if _id in active.flash_id.values else "Excluded"
        _name = "No qualifying cluster"
        if not _match.empty:
            _event_id = _match.storm.iloc[0]
            _name = events.loc[events.event_id == _event_id, "Cluster"].iloc[0]
        detail = mo.md(f"**{_in_view} flash** · {_name}")

    if events.empty:
        event_panel = mo.md("No clusters met the detector thresholds.")
    else:
        _table = events.copy()
        if _event_id is not None:
            _table.loc[_table.event_id == _event_id, "Cluster"] = "● " + _name
            _table = _table.sort_values(
                "event_id", key=lambda ids: ids != _event_id, kind="stable"
            )
        event_panel = mo.ui.table(
            _table.drop(columns="event_id"),
            selection=None,
            page_size=6,
            show_data_types=False,
            show_column_summaries=False,
            label="Events · visible members in active measurements",
        )
    return detail, event_panel


@app.cell
def _(
    active,
    choice,
    ci,
    clusters,
    cutoff,
    detail,
    end,
    event_panel,
    events,
    measurements,
    mo,
    parameters,
    source,
    start,
    visible,
):
    _n = source.sizes["obs"]
    _m = active.sizes["obs"]
    _screen = "All flashes" if cutoff is None else f"Energy ≥ {cutoff:,.3f} fJ"
    _basis = "active" if choice["detect_on"] == "active" else "source"
    _description = (
        f"{_screen}. The detector uses {clusters.attrs['source_flash_count']:,} {_basis} "
        f"flashes and a {choice['radius']} km radius."
    )
    _hist = ci.ui.hist(
        active.to_dataframe(),
        id="energy",
        title="Active flash energy (fJ, log)",
        x="value",
        bin=0.25,
        xscale="log",
    )
    _panels = mo.hstack(
        [mo.vstack([measurements, detail]), mo.vstack([event_panel, _hist])],
        widths=[1, 1],
        align="start",
        wrap=True,
        gap=1.5,
    )
    models_view = ci.ui.dashboard(
        "Lightning · Model explorer",
        _panels
        if _n
        else mo.md("No coverage in this window. Choose 24h to include the study hour."),
        metrics={
            "Active measurements": f"{_m:,} of {_n:,}",
            "Events": f"{len(events)} clusters",
            "Visible cluster members": f"{len(visible):,} of {clusters.sizes['obs']:,}",
        }
        if _n
        else None,
        summary=_description if _n else "",
        status=f"GOES-19 GLM · {start:%d %b %Y %H:%M} – {end:%d %b %Y %H:%M} UTC",
        note=(
            "Coverage · 15 Dec 2026, 07:00–08:00 UTC in four South American regions. "
            f"Exploratory clusters require {parameters['min_flashes']} flashes and "
            f"allow gaps up to {parameters['max_gap_seconds']} seconds."
        ),
        accent="#b29aff",
    )
    models_view
    return (models_view,)


if __name__ == "__main__":
    app.run()
