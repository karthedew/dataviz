# /// script
# requires-python = ">=3.14,<3.15"
#
# [tool.marimo-studio]
# default = "observations"
# view_root = "views"
# ///

import marimo

__generated_with = "0.25.2"
app = marimo.App(width="full", app_title="Lightning")


@app.cell
def _():
    import functools
    import itertools
    import math
    from pathlib import Path

    import marimo as mo
    import pandas as pd

    import constellation_insights as ci
    from notebooks.phenomenologies.lightning import charts, models
    from notebooks.shared.window import interval

    root = Path(__file__).resolve().parents[3]
    return (
        charts,
        ci,
        functools,
        interval,
        itertools,
        math,
        mo,
        models,
        pd,
        root,
    )


@app.cell
def _(mo, source):
    _coverage = (
        "Every good-quality GOES-19 GLM flash from 15 Dec 2026, 07:00–08:00 UTC, "
        "in four South American regions."
        if source.offline
        else "The publisher selects regions from recent uninterrupted stretches of GLM observations. "
        "Only flashes inside these windows enter the comparison."
    )
    about = mo.md(
        f"**Continuous study windows.** {_coverage} The weekly flash sample on the Overview "
        "is a different, intermittent sample and cannot establish storm membership."
    )
    about
    return (about,)


@app.cell
def _(ci):
    # The application sets the range in its toolbar. The editor shows its own.
    controls = ci.ui.controls()
    controls
    return (controls,)


@app.cell
def _(models, root):
    snapshot = models.load(root)
    detector = models.detector(root)
    return detector, snapshot


@app.cell
def _(ci, controls, interval, models, root, snapshot):
    start, end = interval(ci.state(controls), root)
    source = models.within(snapshot, start, end)
    return end, source, start


@app.cell
def _(detector, functools, models, source):
    # One cache for this session and range. Changing only the measurements, or
    # returning to a model, reuses the detections already made.
    @functools.cache
    def detect(cutoff, radius_km):
        return detector(models.screen(source.flashes, cutoff), radius_km)

    return (detect,)


@app.cell
def _(ci, mo, models):
    # The model is shared with the other views through the page address.
    _titles = {m.id: m.title for m in models.MODELS}
    _chosen = ci.ui.shared("model", "baseline", list(_titles))
    model = mo.ui.dropdown(
        {title: key for key, title in _titles.items()},
        value=_titles[_chosen],
        allow_select_none=False,
        label="Model",
    )
    return (model,)


@app.cell
def _(detect, models, source):
    def resolve(key):
        """Measurements and events of one model, from one result, so they agree."""
        return models.resolve(
            source, next(m for m in models.MODELS if m.id == key), detect
        )

    return (resolve,)


@app.cell
def _(model, resolve):
    result = resolve(model.value)
    return (result,)


@app.cell
def _(mo):
    energy_steps = [0, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000]
    shown = mo.ui.radio(
        {"Active measurements": "active", "All source flashes": "source"},
        value="Active measurements",
        label="Flashes",
    )
    # A visual filter. It never reruns the detector.
    energy = mo.ui.range_slider(
        steps=energy_steps,
        value=[energy_steps[0], energy_steps[-1]],
        label="Energy (fJ)",
        show_value=True,
    )
    get_tab, set_tab = mo.state("Measurements")
    get_opened_cluster, set_opened_cluster = mo.state(None)
    return (
        energy,
        energy_steps,
        get_opened_cluster,
        get_tab,
        set_opened_cluster,
        set_tab,
        shown,
    )


@app.cell
def _(pd, result, source):
    # Every flash in the range, named by its row in the snapshot. The flash
    # selection is made over these, so a model or a visual filter that hides a
    # flash never drops the scientist's choice.
    _regions = {s["id"]: s["title"] for s in source.flashes.attrs["storms"]}
    _clusters = dict(zip(result.events.id, result.events.title, strict=True))
    _member = dict(zip(result.members.flash_id, result.members.storm, strict=True))
    _all = source.flashes
    _active = set(result.active.flash_id.values.tolist())
    measured = pd.DataFrame(
        {
            "flash_id": _all.flash_id.values.astype(int),
            "time": pd.to_datetime(_all.time.values).tz_localize("UTC"),
            "lat": _all.lat.values,
            "lon": _all.lon.values,
            "Energy (fJ)": _all.value.values,
            "Region": [_regions[k] for k in _all.storm.values.tolist()],
        }
    )
    measured["UTC"] = measured.time.dt.strftime("%d %b %H:%M:%S.%f").str[:-3]
    measured["Cluster"] = [
        _clusters.get(_member.get(k), "No qualifying cluster")
        for k in measured.flash_id
    ]
    measured["Model"] = [
        "Active" if k in _active else "Excluded" for k in measured.flash_id
    ]
    return (measured,)


@app.cell
def _(energy, measured, shown):
    # What the map, charts and table draw. It never reruns the detector.
    _low, _high = energy.value
    _keep = measured["Energy (fJ)"].between(_low, _high)
    if shown.value == "active":
        _keep &= measured.Model == "Active"
    flashes = measured.loc[_keep].reset_index(drop=True)
    return (flashes,)


@app.cell
def _(ci, result, source):
    _members = result.clusters
    events = result.events.assign(
        outline=[
            ci.ui.hull(
                _members.lat.values[_members.storm.values == key],
                _members.lon.values[_members.storm.values == key],
            )
            for key in result.events.id
        ]
    )
    events["Cluster"] = events.title
    events["First flash"] = events.first_flash.dt.strftime("%H:%M:%S")
    events["Visible / members"] = [
        f"{v:,} / {m:,}" for v, m in zip(events.visible, events.members, strict=True)
    ]
    events["Peak per minute"] = events.peak_per_minute
    # Use every detector member, including flashes hidden by the current model.
    _median = _members.value.to_series().groupby(_members.storm.values).median()
    events["Median (fJ)"] = events.id.map(_median)
    # A flash keeps its ID through every model. A cluster belongs to one detector run.
    flash_version = source.revision
    return events, flash_version


@app.cell
def _(ci, events, flash_version, measured, result):
    flash = ci.ui.selection(
        "flash", source=measured, key="flash_id", version=flash_version
    )
    storm = ci.ui.selection("storm", source=events, key="id", version=result.event_run)
    span = ci.ui.interval("span")
    return flash, span, storm


@app.cell
def _(flash):
    chosen_flash = flash.ui
    return (chosen_flash,)


@app.cell
def _(storm):
    chosen_storm = storm.ui
    return (chosen_storm,)


@app.cell
def _(chosen_storm, get_opened_cluster, set_opened_cluster, set_tab):
    # A cluster picked on a chart or the map opens its replay. Clicking Measurements
    # later restores all flashes; that tab change does not rerun this cell.
    _key = chosen_storm.value
    if _key != get_opened_cluster():
        set_opened_cluster(_key)
        if _key is not None:
            set_tab("Events")


@app.cell
def _(span):
    applied_span = span.ui
    return (applied_span,)


@app.cell
def _(chosen_storm, ci, end, events, flashes, math, result, source, start, tabs):
    def earth(id, height):
        """Replay the study coverage, or the displayed members of one cluster."""
        _key = chosen_storm.value
        if id == "observations" and tabs.value == "Measurements":
            _key = None
        _flashes, _events = flashes, events
        _window = (
            (source.windows[0][0], max(stop for _, stop in source.windows))
            if source.windows
            else (start, end)
        )
        _focus = None
        # Display filters must not move the origin or recolor retained flashes.
        _times = result.active.time.values
        if _key is not None:
            _events = events.loc[events.id == _key]
            _event = _events.iloc[0]
            _ids = result.members.loc[result.members.storm == _key, "flash_id"]
            _flashes = flashes.loc[flashes.flash_id.isin(_ids)]
            _window = (max(_event.start, start), min(_event.end, end))
            _focus = f"{result.event_run}:{_key}"
            _times = result.clusters.time.values[result.clusters.storm.values == _key]
        _scale = (_times.min(), _times.max()) if len(_times) else None
        _flash_layer = ci.ui.points(
            _flashes, id="flashes", title="Flashes", value="Energy (fJ)", unit="fJ",
            label="Cluster", key="flash_id", symbol="flash", color="#b29aff",
            time_scale=_scale,
            coverage=list(source.windows), source=source.agency,
            description="GLM flash centroids in continuous study windows.",
        )  # fmt: skip
        _storm_layer = ci.ui.outlines(
            _events, id="storms", title="Storm cells", value="members",
            unit="flashes", label="title", key="id", coverage=list(source.windows),
            source=source.agency, description="Clusters from the storm detector.",
        )  # fmt: skip
        _zoom = None
        if _key is not None:
            # Open a selected cluster one level closer than the ordinary extent fit.
            _lat, _lon = zip(*_storm_layer.columns["outline"][0], strict=True)
            _lon = [_lon[0] + (lon - _lon[0] + 180) % 360 - 180 for lon in _lon]
            _extent = max(max(_lat) - min(_lat), max(_lon) - min(_lon), 0.5)
            _zoom = max(1, min(8, math.floor(math.log2(360 / _extent)))) + 1
        return ci.ui.atlas(
            "tiles", [_flash_layer, _storm_layer], id=id, window=_window,
            trail_hours=1, height=height, focus=_focus, speed=60, zoom=_zoom,
        )  # fmt: skip

    flash_map = earth("observations", 520)
    return earth, flash_map


@app.cell
def _(ci, flash, flashes, models, source, span, storm):
    _per_minute = models.minute_counts(flashes, source.windows)
    timeline = ci.ui.time_series(
        flashes, time="time", value="Energy (fJ)", label="Flash energy", unit="fJ",
        marker=storm.field("first_flash"), brush=span, tolerance="1min",
    )  # fmt: skip
    per_minute = ci.ui.time_series(
        _per_minute, time="time", value="flashes", label="Flashes per minute",
        marker=storm.field("first_flash"), tolerance="1min",
    )  # fmt: skip
    histogram = ci.ui.hist(
        flashes, id="energy", title="Flash energy (fJ, log)", x="Energy (fJ)",
        bin=0.25, xscale="log",
    )  # fmt: skip
    flash_table = ci.ui.table(
        flashes, selection=flash, columns=["UTC", "Region", "Energy (fJ)", "Cluster",
        "Model"], filter=span, time="time", page_size=50,
    )  # fmt: skip
    return flash_table, histogram, per_minute, timeline


@app.cell
def _(mo, result, source):
    def headline():
        """The numbers that describe this model's result."""
        if not result.covered:
            return mo.md(
                "**No coverage in this time range.** "
                + (
                    "The continuous study hour is 15 Dec 2026, 07:00–08:00 UTC."
                    if source.offline
                    else "No continuous GLM study window was published for this interval."
                )
            )
        _n, _m = source.flashes.sizes["obs"], result.active.sizes["obs"]
        _visible = int(result.events.visible.sum())
        return mo.Html(
            '<div class="ci-study-metrics">'
            f"<dl><dt>Active measurements</dt><dd>{_m:,}</dd><small>of {_n:,}</small></dl>"
            f"<dl><dt>Events</dt><dd>{len(result.events)}</dd><small>clusters</small></dl>"
            f"<dl><dt>Visible members</dt><dd>{_visible:,}</dd>"
            f"<small>of {len(result.members):,}</small></dl></div>"
        )

    def method():
        """What the model does, in words."""
        _m = result.model
        _screen = (
            "All flashes are active."
            if result.cutoff is None
            else f"Flashes at or above {result.cutoff:,.3f} fJ are active."
        )
        _input = "the active flashes" if _m.detect_on == "active" else "every flash"
        return f"**{result.origin}.** {_screen} The detector clusters {_input} within {_m.radius_km} km."

    return headline, method


@app.cell
def _(chosen_storm, ci, events, mo, pd, result):
    # Python answers for the committed cluster. The browser marks an older answer.
    _key = chosen_storm.value
    if _key is None:
        _answer = mo.md("Select a cluster to measure its members.")
    else:
        _members = result.clusters.isel(obs=result.clusters.storm == _key)
        _span = pd.Timedelta(_members.time.max().item() - _members.time.min().item())
        _event = events.loc[events.id == _key].iloc[0]
        _answer = mo.md(
            f"**{_event.title}** · {_members.sizes['obs']:,} members over "
            f"{_span.total_seconds() / 60:.0f} min, median energy "
            f"{_event['Median (fJ)']:,.1f} fJ."
        )
    storm_answer = ci.ui.result(_answer, selection=chosen_storm)
    return (storm_answer,)


@app.cell
def _(events, mo):
    # Keep the stable key through filtering and sorting. Only show study values.
    event_table = None
    if not events.empty:
        _rows = events[
            ["id", "Cluster", "members", "peak_per_minute", "Median (fJ)", "visible"]
        ].rename(
            columns={
                "members": "Members",
                "peak_per_minute": "Peak/min",
                "visible": "Visible",
            }
        )
        # Avoid repeating the member count when the model includes every flash.
        _hidden = ["id"]
        if events.visible.equals(events.members):
            _hidden.append("Visible")
        event_table = mo.ui.table(
            _rows,
            selection="single",
            hidden_columns=_hidden,
            pagination=False,
            show_search=True,
            show_data_types=False,
            show_column_summaries=False,
            header_tooltip={
                "Visible": "Members active in this model",
                "Peak/min": "Most flashes in one minute",
                "Median (fJ)": "Median flash energy across all members",
            },
            format_mapping={
                "Cluster": lambda name: name.replace(" · Cluster ", " · "),
                "Median (fJ)": "{:.1f}",
            },
        )
    return (event_table,)


@app.cell
def _(ci, flash, flashes, measured, mo, result):
    if not result.covered:
        measurements = event_note = mo.md("No coverage in this time range.")
    else:
        measurements = mo.vstack(
            [
                mo.md(f"{len(flashes):,} flashes shown. Select one to name its cluster."),
                # A selected flash that the filter hides still has its details.
                ci.ui.details(
                    measured[["flash_id", "UTC", "Region", "Energy (fJ)", "Cluster",
                              "Model", "lat", "lon"]],
                    selection=flash,
                ),
            ]
        )  # fmt: skip
        event_note = (
            mo.md("**0 events.** No clusters met the detector thresholds.")
            if result.events.empty
            else mo.md(
                "Filter from a column’s **⋯** menu. Check a row to replay its flashes."
            )
        )
    return event_note, measurements


@app.cell
def _(ci, event_table, events, mo, storm):
    # Link the table in a separate cell so Marimo can read its selected row.
    event_list = None
    if event_table is not None:
        _details = events.assign(
            **{
                "Starts (UTC)": events.start.dt.strftime("%H:%M:%S"),
                "Ends (UTC)": events.end.dt.strftime("%H:%M:%S"),
            }
        ).rename(
            columns={
                "region": "Region",
                "members": "Members",
                "visible": "Visible members",
            }
        )
        event_list = mo.vstack(
            [
                ci.ui.link(event_table, selection=storm),
                ci.ui.details(
                    _details, selection=storm,
                    columns=["Cluster", "Region", "Starts (UTC)", "Ends (UTC)",
                             "First flash", "Members", "Visible members", "Peak per minute"],
                ),
            ]
        )  # fmt: skip
    return (event_list,)


@app.cell
def _(event_note, get_tab, measurements, mo, set_tab):
    # The tabs follow their own state, so a model change keeps the open tab. They
    # live apart from the selections: a click must never reach a replaced copy.
    tabs = mo.ui.tabs(
        {"Measurements": measurements, "Events": event_note},
        value=get_tab(),
        on_change=set_tab,
    )
    return (tabs,)


@app.cell
def _(
    about,
    ci,
    energy,
    event_list,
    flash,
    flash_map,
    flash_table,
    headline,
    histogram,
    method,
    mo,
    model,
    per_minute,
    result,
    shown,
    source,
    storm,
    storm_answer,
    tabs,
    timeline,
):
    _filters = mo.Html(
        "<details><summary>Display filters</summary>"
        + mo.vstack(
            [shown, energy, mo.md("The energy filter changes only what is shown.")]
        ).text
        + "</details>"
    )
    _about = mo.Html(
        "<details><summary>About these observations</summary>"
        + about.text
        + "</details>"
    )
    _sidebar = [model, mo.md(method()), headline(), tabs]
    # Keep one table mounted so switching tabs preserves its filters. Tabs keep
    # a second copy of their contents that can issue stale requests on model changes.
    if event_list is not None:
        _hidden = "" if tabs.value == "Events" else " hidden"
        _sidebar.append(mo.Html(f"<div{_hidden}>{event_list.text}</div>"))
        _sidebar.append(storm_answer)
    _sidebar.extend([_filters, _about])
    _workspace = ci.ui.workspace(
        main=ci.ui.link(
            ci.ui.link(flash_map, selection=flash, layer="flashes"),
            selection=storm,
            layer="storms",
        ),
        right=mo.vstack(_sidebar),
        grid=ci.ui.grid(
            ci.ui.row(timeline, height=160),
            ci.ui.row(histogram, per_minute),
            ci.ui.row(flash_table, height=360),
        ),
        share={"model": (model.value, result.version)},
    )
    observations_view = ci.ui.study(
        "Lightning",
        _workspace,
        subtitle="Flash measurements and storm cells",
        source=source.agency + " · GLM",
        accent="#b29aff",
        icon="zap",
        wide_sidebar=True,
    )
    observations_view
    return (observations_view,)


@app.cell
def _(mo, models):
    candidate = mo.ui.dropdown(
        {m.title: m.id for m in models.MODELS[1:]},
        value=models.MODELS[1].title,
        allow_select_none=False,
        label="Compare Baseline with",
    )
    return (candidate,)


@app.cell
def _(
    candidate, charts, ci, energy_steps, itertools, mo, model, resolve, result, source
):
    _pair = (resolve("baseline"), resolve(candidate.value))
    _names = tuple(r.model.title for r in _pair)

    def _row(r):
        row = {
            "Model": r.model.title,
            "Clusters": r.origin if r.covered else "No coverage",
            "Active": r.active.sizes["obs"],
            "Detector input": f"{r.model.detect_on.title()} flashes",
            "Radius (km)": r.model.radius_km,
            "Events": len(r.events),
            "Visible members": int(r.events.visible.sum()),
            "Members": len(r.members),
        }
        if not r.covered:
            # Nothing was observed, which is not a count of zero.
            counts = ("Active", "Events", "Visible members", "Members")
            row |= dict.fromkeys(counts, "No coverage")
        return row

    _summary = mo.ui.table(
        [_row(r) for r in _pair],
        selection=None,
        show_column_summaries=False,
        show_data_types=False,
    )
    # Both series use the same bins and the same vertical scale.
    _bins = list(itertools.pairwise(energy_steps))
    _regions = source.flashes.attrs["storms"]
    _energy = charts.paired(
        "Active flashes by energy",
        [f"{a:,}–{b:,}" for a, b in _bins],
        *(
            [int(r.active.value.where((r.active.value >= a) & (r.active.value < b))
                 .count()) for a, b in _bins]
            for r in _pair
        ),
        names=_names,
        unit="fJ",
    )  # fmt: skip
    _events = charts.paired(
        "Events by region",
        [s["title"].split(",")[0] for s in _regions],
        *([int((r.events.region == s["id"]).sum()) for s in _regions] for r in _pair),
        names=_names,
    )
    # Another detector run has other clusters, so the chosen one cannot follow.
    _values = {"model": (_pair[1].model.id, _pair[1].version)}
    if _pair[1].event_run != result.event_run:
        _values["storm"] = None
    _apply = ci.ui.open_view(
        "observations", label="Use in Observations", values=_values
    )
    _comparison = (
        ci.ui.grid(ci.ui.row(_energy, _events))
        if result.covered
        else ci.ui.grid(ci.ui.row(mo.md("**No coverage in this time range.**")))
    )
    _workspace = ci.ui.workspace(
        main=mo.vstack(
            [
                mo.hstack(
                    [candidate, mo.md(f"Observations uses **{result.model.title}**.")],
                    justify="start",
                    gap=1.5,
                ),
                _summary,
                _apply,
            ]
        ),
        grid=_comparison,
        share={"model": (model.value, result.version)},
    )
    models_view = ci.ui.study(
        "Lightning · Models",
        _workspace,
        subtitle="Compare measurements and events on shared axes",
        source=source.agency + " · GLM",
        accent="#b29aff",
        icon="zap",
    )
    models_view
    return (models_view,)


@app.cell
def _(ci, earth, events, flash, storm):
    def top_clusters():
        """The largest clusters of this model, linked to the storm selection."""
        _top = events.sort_values("members", ascending=False, kind="stable").head(5)
        return ci.ui.table(
            _top, selection=storm, columns=["Cluster", "Visible / members"]
        )

    def linked_map(id, height):
        return ci.ui.link(
            ci.ui.link(earth(id, height), selection=flash, layer="flashes"),
            selection=storm,
            layer="storms",
        )

    return linked_map, top_clusters


@app.cell
def _(ci, end, headline, linked_map, mo, model, result, start, top_clusters):
    _period = f"{start:%d %b %Y %H:%M} – {end:%d %b %Y %H:%M} UTC"
    _workspace = ci.ui.workspace(
        main=linked_map("briefing", 460),
        right=mo.vstack(
            [
                headline(),
                top_clusters() if result.covered else mo.md(""),
            ]
        ),
        share={"model": (model.value, result.version)},
    )
    briefing_view = ci.ui.study(
        "Lightning · Briefing",
        _workspace,
        subtitle=result.model.title,
        source=_period,
        accent="#b29aff",
        icon="zap",
    )
    briefing_view
    return (briefing_view,)


@app.cell
def _(
    ci,
    detector,
    end,
    headline,
    linked_map,
    method,
    mo,
    model,
    result,
    source,
    start,
    top_clusters,
):
    _p = detector.parameters
    _coverage = (
        "; ".join(f"{a:%d %b %Y %H:%M}–{b:%H:%M} UTC" for a, b in source.windows)
        or "none in this range"
    )
    _account = mo.md(f"""
    **Method.** {method()} A cluster needs at least {_p["min_flashes"]} flashes and
    ends after a gap of more than {_p["max_gap_seconds"]} seconds
    (storm detection {detector.version}). Clusters are exploratory.

    **Coverage.** {_coverage}. A range without coverage says so; it is not a count
    of zero.

    **Source.** {source.agency} GLM flash centroids with radiant energy at the
    sensor, from {"the bundled study hour" if source.offline else "published study windows"}.
    The Overview shows an intermittent sample.

    **Revision.** Source {source.revision}, detector run {result.event_run},
    model {result.version}. Range {start:%d %b %Y %H:%M} – {end:%d %b %Y %H:%M} UTC.
    """)
    _workspace = ci.ui.workspace(
        main=linked_map("bulletin", 420),
        right=mo.vstack(
            [
                headline(),
                top_clusters() if result.covered else mo.md(""),
            ]
        ),
        grid=ci.ui.grid(ci.ui.row(_account, height=200)),
        share={"model": (model.value, result.version)},
    )
    bulletin_view = ci.ui.study(
        "Lightning · Bulletin",
        _workspace,
        subtitle=result.model.title,
        source=source.agency + " · GLM",
        accent="#b29aff",
        icon="zap",
    )
    bulletin_view
    return (bulletin_view,)


if __name__ == "__main__":
    app.run()
