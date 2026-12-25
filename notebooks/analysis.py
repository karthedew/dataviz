import marimo

__generated_with = "0.25.2"
app = marimo.App(width="medium", app_title="Analysis · Constellation Insights")


@app.cell(hide_code=True)
def _():
    import icechunk as ic
    import marimo as mo
    import numpy as np
    import pandas as pd

    from constellation_data import plots, volcanology
    from constellation_data.analysis import context_data, groups
    from constellation_data.storage import archive
    from constellation_data.storage.lake import Lake
    from constellation_data.storage.store import Atlas
    from constellation_insights.config.catalog import STUDIES
    from constellation_insights.science import analysis
    from notebooks.shared import publication

    return (
        Atlas,
        Lake,
        STUDIES,
        analysis,
        archive,
        context_data,
        groups,
        ic,
        mo,
        np,
        pd,
        plots,
        publication,
        volcanology,
    )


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
        **Constellation Insights** &nbsp; / &nbsp; Analysis

        # Explore observations across constellations

        Choose a primary measurement or event. Add data from other bodies on the
        same UTC timeline, then edit the Python to test your own model.

        The notebook selection uses published samples. The
        [Full archive](#full-archive) below holds the collected rows themselves, for any
        window they cover, up to seven days per query.
        """),
            mo.accordion({"Change snapshot": version}),
        ]
    )
    return (version,)


@app.cell
def _(Atlas, ic, mo, params, publication, version):
    from constellation_data.storage import history as _history

    try:
        _pin = version.value.strip()
        atlas = None if _pin else publication.shown()  # what the app shows
        if atlas is None:
            _sampled = "sample" in params and not _pin
            atlas = publication.sample() if _sampled else Atlas(snapshot=_pin or None)
        if (
            "from" in params
            and "to" in params
            and atlas.snapshot == params.get("snapshot")
        ):
            atlas = _history.RangeAtlas(
                atlas.repo,
                _history.publications(atlas),
                _history.utc(params["from"]),
                _history.utc(params["to"]),
            )
    except ValueError, OverflowError:
        mo.stop(True, mo.md("The requested time range is unavailable."))
    except ic.InvalidInputError, ic.SnapshotNotFoundError:
        mo.stop(
            True,
            mo.callout(
                "Snapshot unavailable. Enter a snapshot ID above or clear it to use the current version.",
                kind="warn",
            ),
        )
    return (atlas,)


@app.cell(hide_code=True)
def _(STUDIES, analysis, atlas, groups, mo, params, volcanology):
    storms = atlas.storms()
    available = groups(atlas)
    summits = volcanology.sites(atlas)
    _feeds = {
        s.title: key for key, s in STUDIES.items() if f"observations/{key}" in available
    }
    if summits:
        _feeds["Volcanology"] = "volcanology"
    if storms is not None:
        _feeds["Lightning storms"] = "storms"
    for _p in atlas.products():
        _feeds[f"{_p['name']} · {_p['key']}"] = _p["key"]
    _requested = params.get("product") or params.get("study")
    _initial = next(
        (k for k, v in _feeds.items() if v == _requested), next(iter(_feeds))
    )
    feed = mo.ui.dropdown(
        _feeds, value=_initial, label="Primary source", searchable=True
    )
    mo.vstack(
        [
            mo.md(f"**Data source** &nbsp; · &nbsp; Snapshot `{atlas.snapshot}`"),
            feed,
            *(
                [
                    mo.callout(
                        "This source is unavailable in this snapshot. Choose a published source above.",
                        kind="warn",
                    )
                ]
                if _requested and _requested not in _feeds.values()
                else []
            ),
        ]
    )
    return available, feed, storms, summits


@app.cell(hide_code=True)
def _(feed, mo, params, summits):
    volcano = radius = variable = None
    if feed.value == "volcanology":
        _sites = {s["name"]: s["id"] for s in summits}
        _name = next(
            (k for k, v in _sites.items() if v == params.get("volcano", "kilauea")),
            next(iter(_sites)),
        )
        volcano = mo.ui.dropdown(_sites, value=_name, label="Volcano", searchable=True)
        _radius = params.get("radius")
        radius = mo.ui.dropdown(
            ["5", "10", "25", "50"],
            value=_radius if _radius in {"5", "10", "25", "50"} else "25",
            label="Radius (km)",
        )
        variable = mo.ui.dropdown(
            {"Magnitude": "earthquake", "Thermal power": "fire"},
            value="Thermal power" if params.get("variable") == "fire" else "Magnitude",
            label="Measurement",
        )
    mo.hstack(
        [volcano, radius, variable], justify="start", wrap=True
    ) if volcano is not None else None
    return radius, variable, volcano


@app.cell(hide_code=True)
def _(
    atlas,
    feed,
    mo,
    params,
    plots,
    radius,
    storms,
    summits,
    variable,
    volcano,
    volcanology,
):
    product_key = feed.value if "@" in feed.value else None
    summit = None
    if product_key:
        original = atlas.product_observations(product_key)
        study = (
            "storms" if original.attrs["product"]["kind"] == "storms" else "products"
        )
        mo.stop(
            not original.sizes["obs"],
            mo.md("No matching observations in this product."),
        )
    elif volcano is not None:
        study = "volcanology"
        summit = next(s for s in summits if s["id"] == volcano.value)
        original = volcanology.nearby(
            atlas.volcano_observations(variable.value), summit, int(radius.value)
        )
    else:
        study = feed.value
        original = storms if study == "storms" else atlas.study(study)
        mo.stop(not original.sizes["obs"], mo.md("No observations in this range."))
    _same = study == params.get("study") and atlas.snapshot == params.get("snapshot")
    story_group = (
        plots.story_selection(study, original, params["story"])
        if _same and params.get("story")
        else None
    )
    focus = None
    _row = params.get("row", "")
    if (
        _same
        and not story_group
        and not product_key
        and study not in {"storms", "volcanology"}
        and _row.isascii()
        and _row.isdigit()
        and len(_row) < 12
        and int(_row) < original.sizes["obs"]
    ):
        focus = int(_row)
    _caption = story_group[0] if story_group else None
    if focus is not None:
        _caption = f"Only the chosen observation · {original.label.values[focus]}"
    use_group = mo.ui.checkbox(label=_caption, value=True) if _caption else None
    use_group
    return focus, original, product_key, story_group, study, summit, use_group


@app.cell(hide_code=True)
def _(focus, mo, original, params, product_key, story_group, study, use_group):
    _enabled = use_group is not None and use_group.value
    story_key = params["story"] if _enabled and story_group else None
    row = focus if _enabled else None
    readings = story_group[1] if story_key else original
    if row is not None:
        readings = original.isel(obs=[row])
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
    return location, readings, row, source, story_key


@app.cell
def _(location, readings, study):
    observations = readings
    if study == "storms":
        observations = readings.isel(obs=readings.storm == location.value)
    elif study == "weather" and location.value != "All stations":
        observations = readings.isel(obs=readings.label == location.value)
    return (observations,)


@app.cell(hide_code=True)
def _(
    analysis,
    atlas,
    available,
    location,
    mo,
    np,
    observations,
    original,
    params,
    pd,
    row,
    product_key,
    source,
    study,
):
    if study == "storms":
        _case = next(s for s in source["storms"] if s["id"] == location.value)
        _first, _last = (
            pd.Timestamp(_case[k]).tz_convert(None) for k in ("start", "end")
        )
        _intervals = {"1 minute": "1min", "5 minutes": "5min", "15 minutes": "15min"}
        _default = "1 minute"
    else:
        _times = (
            [
                pd.Timestamp(atlas.period["start"], unit="ms"),
                pd.Timestamp(atlas.period["end"] - 1, unit="ms"),
            ]
            if atlas.period
            else atlas.read("orbits").time.values
            if study == "volcanology"
            else original.time.values
            if row is not None
            else observations.time.values
        )
        _first = pd.Timestamp(_times[0]).floor("min")
        _last = pd.Timestamp(_times[-1]).floor("min") + pd.Timedelta("1min")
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
    _lower = float(observations.value.min()) if observations.sizes["obs"] else 0.0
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

    solar_disk = (
        study == "space_weather"
        and _settings.get("flares") == "1"
        and "solar/flares" in available
    )
    if solar_disk:
        # GOES flux samples and the flare catalog may have different coverage.
        _period = atlas.read("solar/flares").attrs
        _first, _last = (
            pd.Timestamp(_period[k]).tz_convert(None) for k in ("start", "end")
        )
    _from, _to = _first, _last
    if solar_disk and _settings.get("day"):
        _day = pd.to_datetime(_settings["day"], format="%Y-%m-%d", errors="coerce")
        if _first.floor("D") <= _day < _last:
            _from = max(_first, _day)
            _to = min(_last, _day + pd.Timedelta("1D"))
    start = mo.ui.datetime(
        _first, _last, value=_bound("start", _from), label="From UTC"
    )
    end = mo.ui.datetime(_first, _last, value=_bound("end", _to), label="Before UTC")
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
    return degree, end, interval, minimum, solar_disk, start, statistic


@app.cell(hide_code=True)
def _(available, mo, params, solar_disk, study, variable):
    _defaults = []
    if study == "storms":
        _defaults = ["orbits", "observations/weather"]
    if study == "volcanology":
        _other = "fire" if variable.value == "earthquake" else "earthquake"
        _defaults = [f"volcanology/{_other}", "volcanology/reports"]
    if solar_disk:
        _defaults = ["solar/flares", "solar/regions"]
    if "compare" in params:
        _defaults = params["compare"].split(",")
    context = mo.ui.multiselect(
        available,
        value=[k for k in _defaults if k in available],
        label="Additional datasets",
        full_width=True,
    )
    mo.vstack(
        [
            mo.md("""
        ## Connect other sources

        Compare groups on the same UTC window. A shared time bin does not
        imply a shared location. Static station inventories keep all times.
        """),
            context,
        ]
    )
    return (context,)


@app.cell(hide_code=True)
def _(atlas, context, mo, observations, params):
    body = None
    if set(context.value) & {"orbits", "operations", "stations"}:
        _catalog = atlas.bodies()
        _names = (
            set(observations.platform.values)
            if "platform" in observations.coords
            else set()
        )
        _options = {"All bodies": None}
        _options.update(
            {f"{b['group']} · {b['name']} ({b['id']})": b["id"] for b in _catalog}
        )
        _matches = [b["id"] for b in _catalog if b["name"] in _names]
        _body = params.get("body", _matches[0] if len(_matches) == 1 else None)
        _key = next((k for k, v in _options.items() if v == _body), "All bodies")
        body = mo.ui.dropdown(
            _options,
            value=_key,
            label="Orbit, station or operations body",
            searchable=True,
        )
    positions = None
    if "solar/flares" in context.value:
        _modes = {
            "All flares": "all",
            "On disk": "mapped",
            "Flare positions": "event",
            "Region centers": "region",
        }
        _mode = next(
            (k for k, v in _modes.items() if v == params.get("locations")), "All flares"
        )
        positions = mo.ui.dropdown(_modes, value=_mode, label="Flare positions")
    mo.vstack([_ui for _ui in (body, positions) if _ui is not None])
    return body, positions


@app.cell(hide_code=True)
def _(analysis, atlas, end, mo, params, positions, start):
    flare = None
    if positions is not None and start.value and end.value:
        _events = analysis.context_window(
            atlas.read("solar/flares"), start.value, end.value
        )
        _events = analysis.flare_positions(_events, positions.value)
        _choices = {"All peaks": None}
        for _event in _events.to_dataframe().to_dict("records"):
            _label = f"{_event['class']} · {_event['peak']:%b %d at %H:%M} UTC · {_event['id']}"
            _choices[_label] = _event["id"]
        _key = next(
            (k for k, v in _choices.items() if v == params.get("flare")), "All peaks"
        )
        flare = mo.ui.dropdown(
            _choices, value=_key, label="Solar flare", searchable=True
        )
    flare
    return (flare,)


@app.cell(hide_code=True)
def _(
    analysis,
    atlas,
    body,
    context,
    degree,
    end,
    flare,
    interval,
    location,
    minimum,
    mo,
    positions,
    product_key,
    publication,
    radius,
    row,
    solar_disk,
    start,
    statistic,
    story_key,
    study,
    variable,
    volcano,
):
    import os as _os
    import shlex as _shlex

    # The bundled week has no snapshot that another process could open.
    _sampled = publication.is_sample(atlas)
    _settings = {
        "study": study,
        "story": story_key,
        "row": row,
        "flares": "1" if solar_disk else None,
        "locations": positions.value if positions is not None else None,
        "flare": flare.value if flare is not None else None,
        "product": product_key,
        "compare": (",".join(context.value) or "none")
        if context.value or study in {"storms", "volcanology"} or solar_disk
        else None,
        "body": (body.value or "all") if body is not None else None,
        "volcano": volcano.value if volcano is not None else None,
        "variable": variable.value if variable is not None else None,
        "radius": radius.value if radius is not None else None,
        "snapshot": None if _sampled else atlas.snapshot,
        "sample": "1" if _sampled else None,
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
    editor_link = analysis.editor_url(
        _os.environ.get("CONSTELLATION_INSIGHTS_EDITOR_PORT"), _settings
    )
    _help = mo.accordion(
        {
            "Start a separate editor from the terminal": mo.md(f"""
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
    mo.vstack(
        [
            *(
                [
                    mo.md(f"""
        **[Edit this selection in marimo ↗]({editor_link})**

        Sign in to the local editor with its launch token. If sign-in opens the default
        notebook, return here and open this link again to restore your selection.
        """)
                ]
                if editor_link
                else []
            ),
            _help,
        ]
    )
    return edit_command, editor_link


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


@app.cell
def _(
    analysis,
    atlas,
    body,
    context,
    context_data,
    end,
    flare,
    interval,
    positions,
    radius,
    start,
    statistic,
    summary,
    summit,
):
    # Additional groups remain xarray datasets. Edit this cell to join by
    # location, body or instrument before aligning scalar measurements in UTC.
    datasets = context_data(
        atlas,
        context.value,
        start.value,
        end.value,
        body=body.value if body is not None else None,
        summit=summit,
        radius_km=int(radius.value) if radius is not None else 25,
    )
    sunspot = None
    if positions is not None:
        _events = analysis.flare_positions(datasets["solar/flares"], positions.value)
        if flare is not None and flare.value:
            _events = _events.isel(flare=_events.id == flare.value)
            if "solar/regions" in datasets and _events.sizes["flare"]:
                # The exact linked report may be dated outside the selected day.
                _reports = atlas.read("solar/regions")
                sunspot = _reports.isel(
                    report=(
                        (_reports.id == _events.region.values[0])
                        & (_reports.time == _events.region_time.values[0])
                    )
                )
        datasets["solar/flares"] = _events
    aligned = analysis.compare(
        summary, datasets, start.value, end.value, interval.value, statistic.value
    )
    return aligned, datasets, sunspot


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
def _(aligned, datasets, mo, sunspot):
    from math import prod as _prod

    def _inspect(df, count):
        return mo.vstack(
            [
                mo.md(f"**{count:,} rows** · Preview of the first 100"),
                mo.ui.table(
                    df.head(100),
                    selection=None,
                    page_size=6,
                    show_column_summaries=False,
                    show_data_types=False,
                    show_download=False,
                ),
            ]
        )

    _tabs = {}
    if len(aligned.columns) > 2:
        _tabs["UTC alignment"] = _inspect(aligned.reset_index(), len(aligned))
    for _path, _ds in datasets.items():
        _preview = _ds.isel({_d: slice(100) for _d in _ds.dims})
        _tabs[_path] = _inspect(
            _preview.to_dataframe().reset_index(), _prod(_ds.sizes.values())
        )

    if sunspot is not None and sunspot.sizes["report"]:
        _tabs["Linked sunspot report · as issued"] = _inspect(sunspot.to_dataframe(), 1)

    mo.vstack(
        [
            mo.md("""
        ### Connected data

        The editable cell exposes raw groups in `datasets`. `aligned` keeps the primary
        statistic and count beside other observation series in separate units.
        The minimum applies only to the primary measurement.
        """),
            mo.ui.tabs(_tabs),
        ]
    ) if _tabs else None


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


@app.cell(hide_code=True)
def _(atlas, mo):
    from constellation_data.storage import polaris as _polaris

    _backend = "Polaris · RustFS" if _polaris.enabled() else "Local filesystem"
    benchmark_reads = mo.ui.run_button(label="Compare serial and parallel reads")
    mo.vstack(
        [
            mo.md(
                f"## Icechunk read performance\n{_backend} · Snapshot `{atlas.snapshot}`"
            ),
            mo.md(
                "Time five reads each of the weekly overview groups with fresh xarray datasets. Storage caches can still be warm. Excludes sign-in, rendering and result checks."
            ),
            benchmark_reads,
        ]
    )
    return (benchmark_reads,)


@app.cell(hide_code=True)
def _(atlas, benchmark_reads, mo):
    mo.stop(not benchmark_reads.value)
    from constellation_data.publishing.benchmark import measure as _measure

    read_timings = _measure(atlas)
    mo.md(
        f"Median for {len(read_timings['groups'])} groups: **{read_timings['serial_ms']} ms** serial, "
        f"**{read_timings['parallel_ms']} ms** with {read_timings['workers']} workers "
        f"(**{read_timings['speedup']}×**). All xarray datasets matched."
    )
    return (read_timings,)


@app.cell(hide_code=True)
def _(Lake, archive, mo):
    lake = Lake()
    archive_sets = archive.catalog(lake)
    archive_heading = mo.md("""
    ## Full archive

    The pages show one weekly snapshot. The archive keeps what the pipeline has
    collected from every constellation and ground network, at the resolution stated
    for each dataset. Some datasets drop their oldest rows, such as flashes after 14
    days, so check where the rows begin. Nothing is loaded until you press the button. Reload the page
    to include rows collected since you opened it.
    """)
    mo.stop(
        not archive_sets,
        mo.vstack(
            [
                archive_heading,
                mo.callout(
                    mo.md("""
    **The archive is empty.** Run `constellation_poll` in Airflow or start the
    local pipeline from the project folder, then reload this page.

    ```sh
    uv run --locked constellation-insights pipeline run
    ```
    """),
                    kind="warn",
                ),
            ]
        ),
    )
    return archive_heading, archive_sets, lake


@app.cell(hide_code=True)
def _(
    archive,
    archive_sets,
    atlas,
    flare,
    location,
    observations,
    original,
    radius,
    row,
    source,
    study,
    summit,
):
    # The event on this page sets the first datasets, window and box of the archive.
    _subject, _times, _title = study, None, None
    archive_place = None
    if study == "storms":
        _case = next(s for s in source["storms"] if s["id"] == location.value)
        _title, _times = _case["title"], (_case["start"], _case["end"])
        _center = [round(degrees, 3) for degrees in _case["center"]]
        archive_place = (
            *_center,
            archive.reach(*_center, observations.lat, observations.lon),
        )
    elif summit is not None:
        _title = f"{summit['name']} during this snapshot"
        _times = atlas.read("orbits").time.values[[0, -1]]
        archive_place = (summit["lat"], summit["lon"], int(radius.value))
    elif row is not None:
        _reading = original.isel(obs=row)
        _title, _times = str(_reading.label.item()), [_reading.time.values] * 2
        if "lat" in _reading.coords and study in archive.NEARBY_KM:
            archive_place = (
                float(_reading.lat),
                float(_reading.lon),
                archive.NEARBY_KM[study],
            )
    elif flare is not None and flare.value:
        _events = atlas.read("solar/flares")
        _event = _events.isel(flare=_events.id.values == flare.value).isel(flare=0)
        _title = f"{_event['class'].item()} flare"
        _times = [_event.start.values, _event.end.values]
    elif study == "products":
        _subject = next(iter(source["product"]["inputs"].values())).split("/")[-1]
    archive_first = archive.opening(archive_sets, _subject, _times)
    archive_event = _title
    return archive_event, archive_first, archive_place


@app.cell(hide_code=True)
def _(archive, archive_event, archive_first, archive_heading, archive_sets, mo):
    _labels = {
        f"{_info.attrs['title']} · {_info.attrs['attribution']} ({_id})": _id
        for _id, _info in archive_sets.items()
    }
    archive_choice = mo.ui.multiselect(
        _labels,
        value=[_label for _label, _id in _labels.items() if _id in archive_first[0]],
        label="Datasets",
        full_width=True,
    )
    mo.vstack(
        [
            archive_heading,
            mo.md(f"Window and place preset from **{archive_event}**.")
            if archive_event
            else mo.md(""),
            archive_choice,
            mo.accordion(
                {
                    f"What the {len(archive_sets)} datasets cover": mo.ui.table(
                        archive.describe(archive_sets),
                        selection=None,
                        page_size=10,
                        wrapped_columns=["Satellites and networks", "Sampling"],
                        show_column_summaries=False,
                        show_data_types=False,
                        show_download=False,
                    )
                }
            ),
        ]
    )
    return (archive_choice,)


@app.cell(hide_code=True)
def _(archive, archive_first, archive_place, archive_sets, mo):
    # These do not depend on the chosen datasets, so adding one keeps the window.
    _first, _last = archive.span(archive_sets)
    archive_start = mo.ui.datetime(
        _first, _last, value=archive_first[1], label="From UTC"
    )
    archive_end = mo.ui.datetime(
        _first, _last, value=archive_first[2], label="Before UTC"
    )
    _lat, _lon, _km = archive_place or (None, None, 100)
    archive_lat = mo.ui.number(value=_lat, label="Latitude", debounce=True)
    archive_lon = mo.ui.number(value=_lon, label="Longitude", debounce=True)
    archive_km = mo.ui.number(
        1, 5000, value=_km, label="Distance to each side (km)", debounce=True
    )
    mo.vstack(
        [
            mo.hstack([archive_start, archive_end], justify="start", gap=1, wrap=True),
            mo.hstack(
                [archive_lat, archive_lon, archive_km],
                justify="start",
                gap=1,
                wrap=True,
            ),
            mo.md(
                "The place is optional. Clear the latitude and longitude to search everywhere."
            ),
        ]
    )
    return archive_end, archive_km, archive_lat, archive_lon, archive_start


@app.cell(hide_code=True)
def _(archive, archive_choice, archive_sets, mo):
    mo.stop(not archive_choice.value, mo.md("Choose at least one dataset."))
    _groups = archive.constellations()
    _bodies = sorted(
        {p for _id in archive_choice.value for p in archive_sets[_id].platforms},
        key=lambda p: (_groups.get(p, ""), p),
    )
    _bodies = {f"{_groups.get(p, 'Other')} · {p}": p for p in _bodies}
    archive_bodies = mo.ui.multiselect(
        _bodies,
        value=list(_bodies),
        label="Satellites and ground networks",
        full_width=True,
    )
    _fields = {}
    for _id in archive_choice.value:
        _info = archive_sets[_id]
        _fixed = {"platform", *archive.identity(_info)}
        _offered = {
            f"{c} · {title}": c
            for c, title in archive.columns(_info).items()
            if c not in _fixed
        }
        _fields[_id] = mo.ui.multiselect(
            _offered,
            value=list(_offered),
            label=_info.attrs["title"],
            full_width=True,
        )
    archive_columns = mo.ui.dictionary(_fields)
    mo.vstack(
        [
            archive_bodies,
            mo.accordion(
                {
                    "Columns": mo.vstack(
                        [
                            mo.md(
                                "Time, platform and the columns that identify a row are always included."
                            ),
                            *archive_columns.elements.values(),
                        ]
                    )
                }
            ),
        ]
    )
    return archive_bodies, archive_columns


@app.cell(hide_code=True)
def _(
    archive,
    archive_bodies,
    archive_choice,
    archive_columns,
    archive_end,
    archive_km,
    archive_lat,
    archive_lon,
    archive_sets,
    archive_start,
    lake,
    mo,
    pd,
):
    _from, _to = archive_start.value, archive_end.value
    mo.stop(
        not _from or not _to or _from >= _to,
        mo.callout("Choose an end time later than the start.", kind="warn"),
    )
    mo.stop(
        _to - _from > pd.Timedelta(days=7),
        mo.callout(
            "Choose at most seven days per archive query. Move both dates to explore another week.",
            kind="warn",
        ),
    )
    _place = (archive_lat.value, archive_lon.value)
    if _place == (None, None):
        _around = None
    else:
        mo.stop(
            None in _place or abs(_place[0]) > 90 or abs(_place[1]) > 180,
            mo.callout(
                "A place needs a latitude from -90 to 90 and a longitude from -180 to 180.",
                kind="warn",
            ),
        )
        mo.stop(
            archive_km.value is None,
            mo.callout("A place needs a distance in kilometers.", kind="warn"),
        )
        _around = (*_place, archive_km.value)

    archive_queries, _rows, archive_mb = {}, [], 0
    for _id, _name in archive.names(archive_choice.value).items():
        _info = archive_sets[_id]
        _kept = [p for p in _info.platforms if p in archive_bodies.value]
        _mapped = "lat" in archive.columns(_info)
        _offered = archive_columns.elements[_id].options
        _left_out = len(archive_columns.value[_id]) < len(_offered)
        _query = {
            "id": _id,
            "start": _from.isoformat(),
            "end": _to.isoformat(),
            "platforms": None if len(_kept) == len(_info.platforms) else _kept,
            "around": _around if _mapped else None,
            "columns": archive_columns.value[_id] if _left_out else None,
        }
        _count, _mb = archive.estimate(lake, **_query)
        _notes = [archive.gap(_info, _from, _to)]
        if not _kept:
            _notes.append("None of its platforms is selected.")
        if _around and not _mapped:
            _notes.append("It has no places on Earth, so the box does not apply.")
        archive_queries[_name] = _query
        archive_mb += _mb
        _rows.append(
            {
                "Dataset": _info.attrs["title"],
                "Rows": _count,
                "About MB": round(_mb, 2),
                "Sampling": _info.sampling.get("note", ""),
                "Note": " ".join(filter(None, _notes)),
            }
        )
    archive_rows = sum(r["Rows"] for r in _rows)
    archive_fits = 0 < archive_rows and archive_mb <= archive.LIMIT_MB
    mo.vstack(
        [
            mo.md("### What this query returns"),
            mo.ui.table(
                pd.DataFrame(_rows),
                selection=None,
                wrapped_columns=["Sampling", "Note"],
                show_column_summaries=False,
                show_data_types=False,
                show_download=False,
            ),
            mo.callout(
                f"This is about {archive_mb:,.0f} MB. The notebook loads at most {archive.LIMIT_MB} MB at once and never drops rows to fit. Choose a shorter window, a place, fewer satellites or fewer columns. The code below has no limit when you run it yourself.",
                kind="danger",
            )
            if archive_mb > archive.LIMIT_MB
            else mo.md(""),
        ]
    )
    return archive_fits, archive_mb, archive_queries, archive_rows


@app.cell(hide_code=True)
def _(archive_fits, archive_mb, archive_rows, mo):
    _size = f"about {archive_mb:,.1f}" if archive_mb >= 0.1 else "under 0.1"
    archive_load = mo.ui.run_button(
        label=f"Load {archive_rows:,} rows · {_size} MB",
        disabled=not archive_fits,
    )
    archive_load
    return (archive_load,)


@app.cell(hide_code=True)
def _(archive, archive_queries, lake, mo):
    archive_code = archive.code(archive_queries, lake.pins)
    mo.accordion(
        {
            "Code for this query": mo.vstack(
                [
                    mo.md(
                        "Copy this into a cell of any notebook in the project. Each dataset becomes one xarray variable."
                    ),
                    mo.ui.code_editor(archive_code, disabled=True),
                ]
            )
        }
    )
    return (archive_code,)


@app.cell
def _(archive, archive_fits, archive_load, archive_queries, lake, mo):
    mo.stop(not (archive_fits and archive_load.value))
    from time import perf_counter as _timer

    # One xarray dataset by plain name, for example loaded["flashes"].
    _start = _timer()
    loaded = archive.load_many(lake, archive_queries)
    _seconds = _timer() - _start
    _rows = sum(_data.sizes["obs"] for _data in loaded.values())
    mo.md(
        f"Loaded **{_rows:,} rows** in **{_seconds:.3f} s** · up to {lake.workers} read workers."
    )
    return (loaded,)


@app.cell(hide_code=True)
def _(loaded, mo):
    _names = {f"{_ds.attrs['title']} · {_n}": _n for _n, _ds in loaded.items()}
    archive_shown = mo.ui.dropdown(_names, value=next(iter(_names)), label="Show")
    mo.vstack(
        [
            mo.md(
                "### Loaded rows\nUse them in your own cells as "
                + ", ".join(f'`loaded["{_n}"]`' for _n in loaded)
                + "."
            ),
            archive_shown,
        ]
    )
    return (archive_shown,)


@app.cell(hide_code=True)
def _(analysis, archive, archive_end, archive_shown, archive_start, loaded, mo):
    _ds = loaded[archive_shown.value]
    _measures = archive.measurements(_ds)
    archive_column = mo.ui.dropdown(
        _measures, value=next(iter(_measures)), label="Measurement"
    )
    _series = {"All rows": {}, **archive.series(_ds)}
    archive_series = mo.ui.dropdown(
        _series,
        value=list(_series)[1] if archive.mixes(_ds) else "All rows",
        label="Series",
        searchable=True,
    )
    _intervals, _best = archive.intervals(archive_start.value, archive_end.value)
    archive_interval = mo.ui.dropdown(_intervals, value=_best, label="Interval")
    archive_statistic = mo.ui.dropdown(
        analysis.STATISTICS, value="Median", label="Statistic"
    )
    mo.hstack(
        [archive_column, archive_series, archive_interval, archive_statistic],
        justify="start",
        gap=1,
        wrap=True,
    )
    return archive_column, archive_interval, archive_series, archive_statistic


@app.cell(hide_code=True)
def _(
    analysis,
    archive,
    archive_column,
    archive_end,
    archive_interval,
    archive_series,
    archive_shown,
    archive_start,
    archive_statistic,
    loaded,
    mo,
):
    _ds = loaded[archive_shown.value]
    archive_timeline, _label = archive.timeline(
        _ds,
        archive_start.value,
        archive_end.value,
        archive_interval.value,
        archive_statistic.value,
        archive_column.value,
        archive_series.value,
    )
    _title = f"{_label} · {archive_series.selected_key}"
    if archive_column.value:
        _title = f"{archive_statistic.selected_key} · {_title}"
    mo.vstack(
        [
            mo.Html(analysis.chart_svg(archive_timeline, _title))
            if _ds.sizes["obs"]
            else mo.md("This dataset has no rows in the query."),
            mo.download(
                data=lambda ds=_ds: ds.to_dataframe().to_csv(index=False).encode(),
                filename=f"{archive_shown.value}.csv",
                mimetype="text/csv",
                label=f"Download all {_ds.sizes['obs']:,} rows as CSV",
            ),
            mo.ui.table(
                _ds.isel(obs=slice(100)).to_dataframe(),
                selection=None,
                page_size=8,
                show_download=False,
                show_column_summaries=False,
                show_data_types=False,
            ),
            mo.md(
                f"Preview of the first 100 rows. Times are UTC. Source: [{_ds.attrs['attribution']}]({_ds.attrs['url']})"
            ),
        ]
    )
    return (archive_timeline,)


@app.cell
def _(archive_interval, loaded, pd):
    # Edit this cell to combine the datasets. It starts by counting their rows on one
    # UTC clock. Rows in the same interval did not have to happen in the same place.
    together = pd.DataFrame(
        {
            name: pd.Series(ds.time.values)
            .dt.floor(archive_interval.value)
            .value_counts()
            for name, ds in loaded.items()
        }
    ).sort_index()
    together
    return (together,)


if __name__ == "__main__":
    app.run()
