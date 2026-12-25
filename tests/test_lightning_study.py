"""The hosted Lightning study: its views, shared choices and what reruns what."""

import json
import re
import runpy
from html import unescape
from pathlib import Path
from types import SimpleNamespace

import marimo as mo
import pytest

import constellation_insights as ci
from constellation_insights.config.views import studio_views
from constellation_insights.notebook_state.session import KEY

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "notebooks/phenomenologies/lightning"
DAY = {"ci_window": "24h"}
REVISION = "d84e3e379fcf"


@pytest.fixture
def run(monkeypatch):
    """Run the notebook in a session that the application opened at ``query``."""

    def session(query=DAY, **defs):
        query = {"_ci_host": "token", **query}
        params = SimpleNamespace(to_dict=lambda: query, get=query.get)
        host = {"assets": "/assets", "imagery": False, "shell": "atlas"}
        host |= {"page": "lightning", "satellite": None}
        meta = SimpleNamespace(request=SimpleNamespace(meta={KEY: host}))
        monkeypatch.delenv("CONSTELLATION_INSIGHTS_DEV_CONFIG", raising=False)
        monkeypatch.setattr(mo, "running_in_notebook", lambda: True)
        monkeypatch.setattr(mo, "query_params", lambda: params)
        monkeypatch.setattr(mo, "app_meta", lambda: meta)
        app = runpy.run_path(str(FOLDER / "notebook.py"))["app"]
        return app.run(defs=defs)[1]

    return session


def html(output):
    return output._repr_html_()


def component(text, tag):
    """The view of the first browser component with this tag."""
    found = re.search(rf"<{tag}[^>]* data-view='([^']*)'", text)
    return json.loads(unescape(found[1]))


def earth_model(output):
    page = unescape(re.search(r"srcdoc='([^']*)'", output.text)[1])
    return json.loads(re.search(r"initial=(\{.*?\}),textures=", page)[1])


def test_measurements_replay_only_the_observed_hour(run):
    defs = run()
    replay = earth_model(defs["flash_map"])
    start, end = defs["source"].windows[0]
    assert replay["replay"]["start"] == int(start.timestamp() * 1000)
    assert replay["replay"]["end"] == int(end.timestamp() * 1000)
    # Overview's 13:15 cursor is outside these bounds, so restore cannot blank the map.
    assert replay["replay"]["start"] <= replay["time"] <= replay["replay"]["end"]
    assert replay["replay"]["speed"] == 60
    layer = replay["replay"]["layers"][0]
    assert layer["symbol"] == "flash"
    assert layer["timeScale"] == [
        min(layer["columns"]["time"]),
        max(layer["columns"]["time"]),
    ]


def test_selected_cluster_replays_its_members_and_own_interval(run):
    base = run()
    selected = base["events"].iloc[0]
    query = {**DAY, "sel.storm": selected.id, "sel.storm.v": base["result"].event_run}

    def tab(name):
        return mo.ui.tabs(
            {"Measurements": "All flashes", "Events": "Clusters"}, value=name
        )

    assert run(query)["tabs"].value == "Events"
    defs = run(query, tabs=tab("Events"))
    replay = earth_model(defs["flash_map"])
    flashes, storms = replay["replay"]["layers"]
    members = defs["result"].members
    ids = set(members.loc[members.storm == selected.id, "flash_id"].astype(str))
    assert set(flashes["columns"]["key"]) == ids
    assert flashes["timeScale"] == [
        min(flashes["columns"]["time"]),
        max(flashes["columns"]["time"]),
    ]
    assert storms["columns"]["key"] == [selected.id]
    assert (replay["replay"]["start"], replay["replay"]["end"]) == (
        int(selected.start.timestamp() * 1000),
        int(selected.end.timestamp() * 1000),
    )
    ordinary_fit = earth_model(
        ci.ui.atlas(
            "tiles",
            [
                ci.ui.outlines(
                    defs["events"].loc[lambda rows: rows.id == selected.id],
                    id="storm",
                    title="Cluster",
                )
            ],
            window=(selected.start, selected.end),
        )
    )
    assert replay["zoom"] == ordinary_fit["zoom"] + 1
    assert replay["center"] == ordinary_fit["center"]
    assert selected.id in replay["embed"]["focus"]
    assert replay["time"] == max(flashes["columns"]["time"])
    # Returning to Measurements restores the full study without dropping the event.
    measurements = run(query, tabs=tab("Measurements"))
    whole = earth_model(measurements["flash_map"])
    assert len(whole["replay"]["layers"][0]["columns"]["key"]) == len(base["flashes"])
    assert measurements["chosen_storm"].value == selected.id
    assert "focus" not in whole["embed"]
    assert whole["zoom"] == earth_model(base["flash_map"])["zoom"]
    assert whole["center"] == earth_model(base["flash_map"])["center"]
    assert (
        whole["replay"]["layers"][0]["timeScale"]
        == earth_model(base["flash_map"])["replay"]["layers"][0]["timeScale"]
    )


def test_retaining_the_same_cluster_does_not_reopen_events_after_a_model_change(run):
    base = run()
    selected = base["events"].iloc[0]
    query = {
        **DAY,
        "sel.model": "bright",
        "sel.storm": selected.id,
        "sel.storm.v": base["result"].event_run,
    }
    changes = []
    controls = {name: base[name] for name in ("energy", "energy_steps", "shown")}
    defs = run(
        query,
        **controls,
        get_tab=lambda: "Measurements",
        set_tab=changes.append,
        get_opened_cluster=lambda: selected.id,
        set_opened_cluster=changes.append,
    )
    assert defs["chosen_storm"].value == selected.id
    assert defs["tabs"].value == "Measurements"
    assert changes == []


def test_cluster_replay_keeps_custom_application_bounds(run):
    query = {"ci_from": "2026-12-15T07:11Z", "ci_to": "2026-12-15T07:21Z"}
    base = run(query)
    selected = base["events"].iloc[0]
    defs = run(
        query | {"sel.storm": selected.id, "sel.storm.v": base["result"].event_run}
    )
    replay = earth_model(defs["flash_map"])["replay"]
    assert replay["start"] >= int(defs["start"].timestamp() * 1000)
    assert replay["end"] <= int(defs["end"].timestamp() * 1000)


def test_display_energy_filter_does_not_move_the_elapsed_flash_color_scale(run):
    base = run()
    controls = {
        name: base[name]
        for name in (
            "energy_steps",
            "shown",
            "get_tab",
            "set_tab",
            "get_opened_cluster",
            "set_opened_cluster",
        )
    }
    controls["energy"] = mo.ui.range_slider(
        steps=base["energy_steps"], value=[100, 10000]
    )
    filtered = run(**controls)
    before = earth_model(base["flash_map"])["replay"]["layers"][0]
    after = earth_model(filtered["flash_map"])["replay"]["layers"][0]
    assert len(after["columns"]["time"]) < len(before["columns"]["time"])
    assert after["timeScale"] == before["timeScale"]


def table_setting(table, name):
    attr = re.search(rf" data-{name}='([^']*)'", table.text)
    return json.loads(unescape(attr[1]))


def test_event_rail_filters_all_clusters_in_one_native_table(run):
    defs = run()
    page = html(defs["event_list"])
    table = defs["event_table"]
    assert isinstance(table, mo.ui.table)
    assert table_setting(table, "show-filters") and table_setting(table, "show-search")
    assert not table_setting(table, "pagination")
    assert table_setting(table, "selection") == "single"
    assert len(summary(page)) == len(defs["events"]) == 12
    assert table_setting(table, "hidden-columns") == ["id", "Visible"]
    assert component(page, "ci-link") == {"id": None}
    assert table.data.id.tolist() == defs["events"].id.tolist()
    details = component(page, "ci-details")
    assert details["fields"] == [
        "Cluster",
        "Region",
        "Starts (UTC)",
        "Ends (UTC)",
        "First flash",
        "Members",
        "Visible members",
        "Peak per minute",
    ]


def test_event_table_publishes_the_original_key_after_filtering_and_sorting(run):
    base = run()
    rows = base["events"]
    subset = rows.loc[rows.members.between(140, 200)].sort_values("members")
    selected = mo.ui.table(
        subset[["id", "Cluster"]], selection="single", initial_selection=[0]
    )
    defs = run(
        event_table=selected,
        tabs=mo.ui.tabs({"Measurements": "", "Events": ""}, value="Events"),
    )
    page = html(defs["observations_view"])
    assert page.count("<marimo-table ") == 1
    assert component(page, "ci-link") == {"id": subset.iloc[0].id}


def test_event_table_keeps_numeric_values_for_all_members_of_a_bright_cluster(run):
    defs = run({**DAY, "sel.model": "bright"})
    table = defs["event_table"]
    assert table_setting(table, "hidden-columns") == ["id"]
    result = defs["result"]
    for column in ("Members", "Visible", "Peak/min", "Median (fJ)"):
        assert table.data[column].dtype.kind in "iuf"
    rows = table.data.set_index("id")
    for event in result.events.itertuples():
        row = rows.loc[event.id]
        flashes = result.clusters.isel(obs=result.clusters.storm == event.id)
        assert row["Members"] == event.members
        assert row["Visible"] == event.visible
        assert row["Peak/min"] == event.peak_per_minute
        assert row["Median (fJ)"] == pytest.approx(float(flashes.value.median()))


def test_views_are_studio_projects_with_observations_first():
    views = studio_views(FOLDER / "notebook.py")
    assert views.default == "observations"
    assert set(views.names) == {"observations", "models", "briefing", "bulletin"}
    for name in views.names:
        page = (FOLDER / "views" / name / "index.html").read_text()
        assert f'<marimo-output value="{name}_view">' in page
    fire = ROOT / "notebooks/phenomenologies/fire/notebook.py"
    assert studio_views(fire).names == ("observations",)


def test_observations_layout_and_the_shared_model(run):
    defs = run()
    page = html(defs["observations_view"])
    assert page.count('class="ci-workspace"') == 1
    assert "<h1>Lightning</h1>" in page
    assert '<article class="ci-study" data-wide-sidebar' in page
    assert 'data-regions="main right"' in page
    assert ">Measurements<" in page or "Measurements" in page
    assert "different, intermittent sample" in page and "continuous" in page
    share = component(page, "ci-share")
    model, version = share["values"]["model"]
    assert model == "baseline" and version == defs["result"].version
    assert share["outdated"] == []
    for view in ("models_view", "briefing_view", "bulletin_view"):
        assert 'class="ci-study"' in html(defs[view])
        assert component(html(defs[view]), "ci-share")["values"]["model"] == [
            model,
            version,
        ]


def test_the_address_chooses_the_model_and_says_when_it_changed(run):
    chosen = run({**DAY, "sel.model": "compact"})
    assert chosen["result"].model.id == "compact" and len(chosen["result"].events) == 8
    stale = run({**DAY, "sel.model": "compact", "sel.model.v": "0123456789ab"})
    assert component(html(stale["observations_view"]), "ci-share")["outdated"] == [
        "model"
    ]
    assert stale["result"].model.id == "compact"
    assert run({**DAY, "sel.model": "nonsense"})["result"].model.id == "baseline"


def test_which_selection_survives_which_change(run):
    base, bright = run(), run({**DAY, "sel.model": "bright"})
    compact = run({**DAY, "sel.model": "compact"})
    # A flash keeps its ID in every model. A cluster belongs to one detector run.
    assert base["flash"].version == bright["flash"].version == REVISION
    assert compact["flash"].version == REVISION
    assert base["storm"].version == bright["storm"].version
    assert compact["storm"].version != base["storm"].version
    assert set(base["storm"].ids) == set(bright["storm"].ids)
    # An ID follows its seed, so another run can reuse it for other members.
    sizes = [dict(zip(d["events"].id, d["events"].members)) for d in (base, compact)]
    shared = sizes[0].keys() & sizes[1].keys()
    assert shared and any(sizes[0][k] != sizes[1][k] for k in shared)


def test_a_deep_link_to_missing_data_is_unavailable(run):
    gone = run({**DAY, "sel.flash": "999999", "sel.flash.v": REVISION})
    assert gone["flash"].spec()["status"] == "unavailable"
    other = run({**DAY, "sel.flash": "7", "sel.flash.v": "0123456789ab"})
    assert other["flash"].spec()["status"] == "unavailable"
    kept = run({**DAY, "sel.flash": "7", "sel.flash.v": REVISION})
    assert kept["flash"].spec()["status"] == "selected"


def test_a_flash_the_model_leaves_out_stays_selected(run):
    # Flash 3 (49 fJ) is below the Bright cutoff. Applying the model, or a link
    # made after applying it, keeps the flash and its details, marked Excluded.
    bright = run(
        {**DAY, "sel.model": "bright", "sel.flash": "3", "sel.flash.v": REVISION}
    )
    assert bright["result"].cutoff > 49.3
    assert 3 not in set(bright["flashes"].flash_id)
    assert bright["flash"].spec()["status"] == "selected"
    details = component(html(bright["observations_view"]), "ci-details")
    fields = dict(zip(details["fields"], details["rows"]["3"], strict=True))
    assert fields["Model"] == "Excluded"


@pytest.mark.parametrize(
    "candidate,storm",
    [("bright", False), ("compact", True), ("bright_clusters", True)],
)
def test_models_view_clears_the_storm_only_for_another_run(run, candidate, storm):
    defs = run(candidate=SimpleNamespace(value=candidate))
    opened = component(html(defs["models_view"]), "ci-open")
    assert opened["view"] == "observations" and opened["label"] == "Use in Observations"
    assert opened["values"]["model"][0] == candidate
    assert ("storm" in opened["values"]) is storm
    if storm:
        assert opened["values"]["storm"] == [None, None]


def summary(text):
    """The rows of the first Marimo table in a view."""
    found = re.search(r"<marimo-table[^>]* data-data='([^']*)'", text)
    return json.loads(json.loads(unescape(found[1])))


COUNTS = ("Active", "Events", "Visible members", "Members")


def test_no_coverage_differs_from_zero_events(run):
    outside = run({"ci_from": "2026-12-11T10:01Z", "ci_to": "2026-12-11T16:02Z"})
    assert not outside["result"].covered
    assert outside["event_table"] is None
    for view in ("observations_view", "models_view", "briefing_view"):
        assert "No coverage in this time range" in html(outside[view])
    page = html(outside["observations_view"])
    assert "0 events" not in page
    # There are no clusters to select.
    assert "Select a cluster" not in page
    # The comparison names the models but counts nothing.
    for row in summary(html(outside["models_view"])):
        assert {row[k] for k in COUNTS} == {"No coverage"}, row
    top = run({**DAY, "sel.model": "top_clusters"})
    assert top["event_table"] is None
    page = html(top["observations_view"])
    assert top["result"].covered and "0 events" in page
    assert "No coverage in this time range" not in page
    assert "Select a cluster" not in page
    rows = summary(
        html(run(candidate=SimpleNamespace(value="top_clusters"))["models_view"])
    )
    assert [(r["Model"], r["Events"], r["Members"]) for r in rows] == [
        ("Baseline", 12, 2917),
        ("Top 10% clusters", 0, 0),
    ]


def test_the_range_reaches_every_output(run):
    rows = json.loads((ROOT / "data/storms.json").read_bytes())["records"]
    start, end = "2026-12-15T07:10:00", "2026-12-15T07:20:00"
    defs = run({"ci_from": "2026-12-15T07:10Z", "ci_to": "2026-12-15T07:20Z"})
    expected = sum(start <= r["time"][:19] < end for r in rows)
    assert defs["source"].flashes.sizes["obs"] == expected == len(defs["flashes"])
    assert "Range 15 Dec 2026 07:10 – 15 Dec 2026 07:20 UTC" in html(
        defs["bulletin_view"]
    )


def _cells(app):
    """Each cell's names, and the names it reads."""
    return [
        (set(cell.defs), set(cell.refs)) for _, cell in app._cell_manager.valid_cells()
    ]


def _inputs(cells, name):
    """Every name that a definition depends on, through any number of cells."""
    wanted, seen = {name}, set()
    while wanted:
        current = wanted.pop()
        seen.add(current)
        for defs, refs in cells:
            if current in defs:
                wanted |= refs - seen
    return seen


def test_visual_choices_never_rerun_the_detector():
    app = runpy.run_path(str(FOLDER / "notebook.py"))["app"]
    cells = _cells(app)
    visual = {"energy", "shown", "span", "applied_span", "get_tab", "candidate"}
    selected = {"chosen_flash", "chosen_storm", "flash", "storm"}
    for name in ("detect", "result"):
        assert not _inputs(cells, name) & (visual | selected), name
    # The energy filter and the flashes shown change only what is drawn.
    assert {"energy", "shown"} <= _inputs(cells, "flashes")
    # They never redeclare the flash selection, which would drop a hidden choice.
    assert not _inputs(cells, "flash") & visual


def test_a_selection_never_rebuilds_the_tabs():
    # A rebuilt tabs element drops a click made while the selection reran.
    cells = _cells(runpy.run_path(str(FOLDER / "notebook.py"))["app"])
    assert not _inputs(cells, "tabs") & {
        "chosen_flash",
        "chosen_storm",
        "applied_span",
        "event_table",
    }
