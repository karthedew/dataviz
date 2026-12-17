import marimo

__generated_with = "0.25.2"
app = marimo.App(width="medium", app_title="Observation analysis · Orbital")


@app.cell(hide_code=True)
def _():
    import icechunk as ic
    import marimo as mo
    import numpy as np
    import pandas as pd

    from dataviz import analysis, plots
    from dataviz.catalog import STUDIES
    from dataviz.store import Atlas

    return Atlas, STUDIES, analysis, ic, mo, np, pd, plots


@app.cell(hide_code=True)
def _(mo):
    _query = {}
    if mo.running_in_notebook():
        _query = {**mo.cli_args().to_dict(), **mo.query_params().to_dict()}
    params = {k: str(v) for k, v in _query.items() if isinstance(v, (str, float, int))}
    return (params,)


@app.cell(hide_code=True)
def _(mo, params):
    version = mo.ui.text(
        value=params.get("snapshot", ""),
        placeholder="Current snapshot",
        label="Icechunk snapshot ID",
    )
    mo.vstack(
        [
            mo.md("""
        # Observation analysis

        Choose a source and time window, then compare models on the same observations.
        To change the Python, open the editor instructions below the filters.
        """),
            mo.accordion({"Change snapshot": version}),
        ]
    )
    return (version,)


@app.cell
def _(Atlas, ic, mo, version):
    try:
        atlas = Atlas(snapshot=version.value.strip() or None)
    except ic.InvalidInputError, ic.SnapshotNotFoundError:
        mo.stop(
            True,
            mo.callout(
                "Snapshot unavailable. Enter a local ID above or clear it to use the current version.",
                kind="warn",
            ),
        )
    return (atlas,)


@app.cell(hide_code=True)
def _(STUDIES, atlas, mo, params):
    storms = atlas.storms()
    _feeds = {s.title: key for key, s in STUDIES.items()}
    if storms is not None:
        _feeds["Lightning storms"] = "storms"
    for _p in atlas.products():
        _feeds[f"{_p['name']} · {_p['key']}"] = _p["key"]
    _requested = params.get("product") or params.get("study")
    _initial = next(
        (k for k, v in _feeds.items() if v == _requested), next(iter(_feeds))
    )
    feed = mo.ui.dropdown(_feeds, value=_initial, label="Study")
    mo.vstack(
        [
            mo.md(f"**Data source** &nbsp; · &nbsp; Snapshot `{atlas.snapshot}`"),
            feed,
            *(
                [
                    mo.callout(
                        "This product is unavailable in this snapshot. Choose a published source above.",
                        kind="warn",
                    )
                ]
                if params.get("product") and _requested not in _feeds.values()
                else []
            ),
        ]
    )
    return feed, storms


@app.cell(hide_code=True)
def _(atlas, feed, mo, params, plots, storms):
    product_key = feed.value if "@" in feed.value else None
    if product_key:
        original = atlas.product_observations(product_key)
        study = (
            "storms" if original.attrs["product"]["kind"] == "storms" else "products"
        )
        mo.stop(
            not original.sizes["obs"],
            mo.md("No matching observations in this product."),
        )
    else:
        study = feed.value
        original = storms if study == "storms" else atlas.study(study)
    _same = study == params.get("study") and atlas.snapshot == params.get("snapshot")
    story_group = (
        plots.story_selection(study, original, params["story"])
        if _same and params.get("story")
        else None
    )
    use_group = (
        mo.ui.checkbox(label=story_group[0], value=True) if story_group else None
    )
    use_group
    return original, product_key, story_group, study, use_group


@app.cell(hide_code=True)
def _(mo, original, params, product_key, story_group, study, use_group):
    story_key = params["story"] if use_group is not None and use_group.value else None
    readings = story_group[1] if story_key else original
    source = readings.attrs
    location = None
    if study == "storms":
        _regions = {s["title"]: s["id"] for s in source["storms"]}
        _region = next(
            (k for k, v in _regions.items() if v == params.get("storm")),
            next(iter(_regions)),
        )
        location = mo.ui.dropdown(
            _regions,
            value=_region,
            label="Flash cluster" if product_key else "Storm region",
        )
    elif study == "weather":
        _airports = ["All stations", *sorted(set(readings.label.values))]
        location = mo.ui.dropdown(
            _airports,
            value=params.get("airport")
            if params.get("airport") in _airports
            else "All stations",
            searchable=True,
            label="Airport",
        )
    mo.vstack(
        [
            *([location] if location is not None else []),
            *(
                [
                    mo.md(
                        "Times mark the start of each published interval. Counts below refer to populated summaries. The observations CSV includes each interval’s input count."
                    )
                ]
                if study == "products"
                else []
            ),
            mo.md(
                f"**{source['variable']} ({source['unit']})** · [{source['agency']}]({source['source_url']})  \n{source['description']}"
            ),
        ]
    )
    return location, readings, source, story_key


@app.cell
def _(location, readings, study):
    observations = readings
    if study == "storms":
        observations = readings.isel(obs=readings.storm == location.value)
    elif study == "weather" and location.value != "All stations":
        observations = readings.isel(obs=readings.label == location.value)
    return (observations,)


@app.cell(hide_code=True)
def _(analysis, location, mo, np, observations, params, pd, product_key, source, study):
    if study == "storms":
        _case = next(s for s in source["storms"] if s["id"] == location.value)
        _first, _last = (
            pd.Timestamp(_case[k]).tz_convert(None) for k in ("start", "end")
        )
        _intervals = {"1 minute": "1min", "5 minutes": "5min", "15 minutes": "15min"}
        _default = "1 minute"
    else:
        _first = pd.Timestamp(observations.time.values[0]).floor("min")
        _last = pd.Timestamp(observations.time.values[-1]).floor("min") + pd.Timedelta(
            "1min"
        )
        _intervals = {
            "15 minutes": "15min",
            "1 hour": "1h",
            "3 hours": "3h",
            "6 hours": "6h",
            "1 day": "1D",
        }
        _default = "3 hours"
    if study == "products":
        _hours = source["product"]["parameters"].get("hours")
        if _hours:
            _last = pd.Timestamp(observations.time.values[-1]) + pd.Timedelta(
                hours=_hours
            )
            _default = next(
                (
                    k
                    for k, v in _intervals.items()
                    if pd.Timedelta(v) == pd.Timedelta(hours=_hours)
                ),
                _default,
            )
    _lower = float(observations.value.min())
    if not np.isfinite(_lower):
        _lower = 0.0
    _settings = (
        params
        if params.get("study", "weather") == study
        and params.get("product") == product_key
        else {}
    )
    if _settings:
        try:
            _requested = float(_settings.get("min", _lower))
        except TypeError, ValueError:
            _requested = _lower
        if np.isfinite(_requested):
            _lower = _requested

    def _bound(key, default):
        try:
            stamp = pd.Timestamp(_settings.get(key, default))
            if not stamp.tzinfo and _first <= stamp <= _last:
                return stamp
        except ValueError, OverflowError:
            pass
        return default

    def _option(key, choices, default):
        return next(
            (k for k, v in choices.items() if str(v) == _settings.get(key)), default
        )

    start = mo.ui.datetime(
        _first, _last, value=_bound("start", _first), label="From UTC"
    )
    end = mo.ui.datetime(_first, _last, value=_bound("end", _last), label="Before UTC")
    minimum = mo.ui.number(
        value=_lower, label=f"Minimum ({source['unit']})", debounce=True
    )
    interval = mo.ui.dropdown(
        _intervals, value=_option("interval", _intervals, _default), label="Interval"
    )
    statistic = mo.ui.dropdown(
        analysis.STATISTICS,
        value=_option("statistic", analysis.STATISTICS, "Median"),
        label="Statistic",
    )
    _models = {"Constant mean": 0, "Linear": 1, "Quadratic": 2}
    degree = mo.ui.dropdown(
        _models, value=_option("degree", _models, "Linear"), label="Model"
    )
    mo.vstack(
        [
            mo.hstack([start, end], justify="start", gap=1, wrap=True),
            mo.hstack(
                [minimum, interval, statistic, degree],
                justify="start",
                gap=1,
                wrap=True,
            ),
        ]
    )
    return degree, end, interval, minimum, start, statistic


@app.cell(hide_code=True)
def _(
    atlas,
    degree,
    end,
    interval,
    location,
    minimum,
    mo,
    product_key,
    start,
    statistic,
    story_key,
    study,
):
    import shlex as _shlex

    _settings = {
        "study": study,
        "story": story_key,
        "product": product_key,
        "snapshot": atlas.snapshot,
        "interval": interval.value,
        "statistic": statistic.value,
        "degree": degree.value,
        "min": minimum.value,
        "start": start.value.isoformat() if start.value else None,
        "end": end.value.isoformat() if end.value else None,
    }
    if location is not None:
        _settings["storm" if study == "storms" else "airport"] = location.value
    _flags = [f"--{k}={v}" for k, v in _settings.items() if v is not None]
    edit_command = _shlex.join(
        [
            "uv",
            "run",
            "--locked",
            "marimo",
            "edit",
            "notebooks/analysis.py",
            "--",
            *_flags,
        ]
    )
    mo.accordion(
        {
            "Edit this selection in marimo": mo.md(f"""
    Run this command from the project folder to open a local editor with the same snapshot and controls.

    ```sh
    {edit_command}
    ```

    Change the cell defining `summary` to try a different aggregation, or the cell defining
    `model` to fit a new baseline. The chart and residuals depend on `results`.
    Saving changes updates the notebook source. The Icechunk snapshot stays read-only.
    """)
        }
    )
    return (edit_command,)


@app.cell
def _(analysis, end, minimum, mo, observations, start):
    mo.stop(
        not start.value or not end.value or start.value >= end.value,
        mo.callout("Choose an end time later than the start.", kind="warn"),
    )
    selected = analysis.select(observations, start.value, end.value, minimum.value)
    return (selected,)


@app.cell
def _(analysis, end, interval, selected, start, statistic):
    summary = analysis.aggregate(
        selected, start.value, end.value, interval.value, statistic.value
    )
    return (summary,)


@app.cell(hide_code=True)
def _(mo, selected, summary):
    mo.hstack(
        [
            mo.stat(f"{selected.sizes['obs']:,}", "Selected observations"),
            mo.stat(
                f"{(summary['count'] > 0).sum():,} / {len(summary):,}",
                "Intervals with data",
            ),
            mo.stat(f"{summary['count'].max():,}", "Most rows in one interval"),
        ],
        wrap=True,
    )


@app.cell(hide_code=True)
def _(mo):
    mo.md("""
    ## Fit a baseline

    Each populated UTC interval receives equal weight. The first and last intervals
    may be partial. Empty intervals remain gaps, including those created by the filter.
    """)


@app.cell
def _(degree, np, summary):
    # Change this fit to explore a different baseline. Time is in elapsed hours.
    hours = (summary.index - summary.index[0]).total_seconds().to_numpy() / 3600
    values = summary["value"].to_numpy()
    observed = np.isfinite(values)
    model = None
    fitted = np.full(len(hours), np.nan)
    if observed.sum() > degree.value:
        model = np.polynomial.Polynomial.fit(
            hours[observed], values[observed], deg=degree.value
        ).convert()
        fitted[observed] = model(hours[observed])
    results = summary.assign(trend=fitted, residual=values - fitted)
    return (model, results)


@app.cell(hide_code=True)
def _(analysis, degree, mo, model, np, results, source, statistic):
    _label = f"{statistic.selected_key} · {source['variable']} ({source['unit']})"
    if model is None:
        _metrics = f"The {degree.selected_key.lower()} fit needs at least {degree.value + 1} populated interval(s)."
    else:
        _error = np.sqrt(np.nanmean(results["residual"] ** 2))
        _metrics = f"**{degree.selected_key}** · Root mean squared error on fitted intervals &nbsp; {_error:.4g} {source['unit']}"
        if degree.value == 1:
            _metrics += (
                f" · Slope &nbsp; {model.coef[1]:+.4g} {source['unit']} per hour"
            )
    mo.vstack(
        [
            mo.Html(analysis.chart_svg(results, _label)),
            mo.md(_metrics),
            mo.md("""
        This fit describes the selected sample only. Coverage, the mix of locations and
        the minimum filter can all affect it. Lower error on the fitted intervals
        does not establish better predictions on new data.
        """),
        ]
    )


@app.cell(hide_code=True)
def _(
    analysis,
    atlas,
    degree,
    interval,
    mo,
    product_key,
    results,
    selected,
    source,
    statistic,
    study,
):
    records = analysis.preview(selected)
    intervals = results.reset_index().assign(
        interval=interval.value,
        statistic=statistic.value,
        unit=source["unit"],
        baseline=degree.selected_key,
        snapshot=atlas.snapshot,
    )

    if product_key:
        records = records.assign(product=product_key, snapshot=atlas.snapshot)
        intervals = intervals.assign(product=product_key)

    def _preview(frame, name):
        return mo.vstack(
            [
                mo.download(
                    data=lambda: frame.to_csv(index=False).encode(),
                    filename=f"{study}-{name}.csv",
                    mimetype="text/csv",
                    label=f"Download all {len(frame):,} rows as CSV",
                ),
                mo.ui.table(
                    frame.head(100),
                    selection=None,
                    page_size=8,
                    show_download=False,
                    show_column_summaries=False,
                    show_data_types=False,
                ),
            ]
        )

    mo.vstack(
        [
            mo.md(
                "## Inspect and export\nThe previews show up to 100 rows. Times are UTC."
            ),
            mo.ui.tabs(
                {
                    "Observations": _preview(records, "observations"),
                    "Intervals and residuals": _preview(intervals, "intervals"),
                }
            ),
        ]
    )
    return intervals, records


if __name__ == "__main__":
    app.run()
