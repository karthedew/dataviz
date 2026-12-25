"""Choices keep a stable ID between components, Python and the page address."""

import json
import re
from datetime import UTC, datetime, timedelta, timezone
from html import unescape

import marimo as mo
import numpy as np
import pandas as pd
import pytest

import constellation_insights as ci
from constellation_insights.notebook_state import selections

ui = ci.ui
FLARES = pd.DataFrame(
    {
        "id": ["a", "b", "c"],
        "class": ["C1.0", "M2.0", "X1.0"],
        "peak": ["2026-12-10T05:00:00Z", "2026-12-10T05:00:00.000Z", None],
        "lat": [10.0, None, 3.0],
        "lon": [20.0, None, 95.0],
    }
)


def flare(**options):
    return ui.selection("flare", **{"source": FLARES, "key": "id"} | options)


def view(component):
    return json.loads(unescape(re.search(r"data-view='([^']*)'", component.text)[1]))


def spec(component):
    found = re.search(r"data-selection='([^']*)'", component.text)
    return json.loads(unescape(found[1]))


def commit(control, **message):
    """What the browser types into the hidden control."""
    declared = control._declaration
    sent = {"v": 1, "name": declared.name, "revision": 1, **message}
    control._update(json.dumps(sent))


@pytest.fixture
def address(monkeypatch):
    def visit(**query):
        params = type("Query", (dict,), {"to_dict": lambda q: dict(q)})(query)
        monkeypatch.setattr(selections.mo, "running_in_notebook", lambda: True)
        monkeypatch.setattr(selections.mo, "query_params", lambda: params)

    return visit


def test_python_reads_the_original_id_type():
    sel = ui.selection("flash", source=[{"id": 7}, {"id": 8}], key="id")
    chosen = sel.ui
    assert (chosen.value, chosen.status, chosen.revision) == (None, "empty", 0)
    commit(chosen, scope=sel.scope, id="8", revision=3)
    assert (chosen.value, chosen.status, chosen.revision) == (8, "selected", 3)
    commit(chosen, scope=sel.scope, id=None, revision=4)
    assert (chosen.value, chosen.status) == (None, "empty")


def test_a_change_that_arrives_late_is_ignored():
    sel = ui.selection("flash", source=[{"id": 7}, {"id": 8}], key="id")
    commit(sel.ui, scope=sel.scope, id="8", revision=2)
    commit(sel.ui, scope=sel.scope, id="7", revision=1)
    assert (sel.ui.value, sel.ui.revision) == (8, 2)
    # A retry repeats its revision, and Python takes it again.
    commit(sel.ui, scope=sel.scope, id="8", revision=2)
    commit(sel.ui, scope=sel.scope, id=None, revision=3)
    assert (sel.ui.value, sel.ui.revision) == (None, 3)
    span = ui.interval("span")
    later = {"from": "2026-12-15T07:00Z", "to": "2026-12-15T08:00Z"}
    commit(span.ui, revision=2, **later)
    commit(span.ui, revision=1, **{"from": None, "to": None})
    assert span.ui.value is not None


def test_a_message_for_other_data_selects_nothing():
    old, new = flare(version=1), flare(version=2)
    assert old.scope != new.scope != flare(source=FLARES[:2], version=2).scope
    commit(new.ui, scope=old.scope, id="a")
    assert new.ui.value is None
    for text in ("", "[]", "nonsense", '{"v":2}'):
        new.ui._update(text)
        assert (new.ui.value, new.ui.revision) == (None, 0)


def test_links_select_only_the_same_record_of_the_same_data(address):
    address(**{"sel.flare": "b", "sel.flare.v": "1"})
    assert (flare(version=1).ui.value, flare(version=1).spec()["status"]) == (
        "b",
        "selected",
    )
    changed = flare(version=2)
    assert (changed.ui.value, changed.ui.status) == (None, "unavailable")
    assert changed.spec()["status"] == "unavailable"
    # A person can still choose that ID in the new data.
    commit(changed.ui, scope=changed.scope, id="b")
    assert changed.ui.value == "b"
    address(**{"sel.flare": "gone"})
    assert (flare().ui.value, flare().ui.status) == (None, "unavailable")
    assert flare(requested="a").ui.value == "a"


def test_a_new_time_range_drops_what_it_lacks_without_calling_it_missing(address):
    def visit(id, version="1"):
        address(**{"sel.flare": id, "sel.flare.v": version, "_ci_carried": "1"})
        chosen = flare(version=1)
        return chosen.ui.value, chosen.ui.status, chosen.spec()["dropped"]

    assert visit("b") == ("b", "selected", False)
    assert visit("gone") == (None, "empty", True)
    # The same ID in other data could be another record.
    assert visit("b", version="2") == (None, "empty", True)
    # A link someone made still says what it lacks.
    address(**{"sel.flare": "gone", "_ci_carried": "0"})
    assert (flare().ui.status, flare().spec()["dropped"]) == ("unavailable", False)


@pytest.mark.parametrize(
    "build, error, text",
    [
        (
            lambda: flare(source=[{"id": "a"}, {"id": "a"}]),
            ValueError,
            "Selection 'flare': id='a' appears more than once.",
        ),
        (
            lambda: flare(key="nope"),
            ValueError,
            "Selection 'flare': the source has no 'nope' column.",
        ),
        (
            lambda: flare(source=[{"id": 1.5}]),
            ValueError,
            "Selection 'flare': row 0 has id=1.5. Use text or whole-number IDs.",
        ),
        (
            lambda: flare(source=[{"id": "a"}, {"id": "x" * 201}]),
            ValueError,
            (
                "Selection 'flare': row 1 has 201 characters in id. "
                "Use at most 200, because the page address carries it."
            ),
        ),
        (
            lambda: flare(version="v" * 201),
            ValueError,
            (
                "Selection 'flare': version has 201 characters. "
                "Use at most 200, such as a hash of the data."
            ),
        ),
        (
            lambda: flare().field("nope"),
            ValueError,
            "Selection 'flare' has no field 'nope'.",
        ),
        (
            lambda: flare().value,
            AttributeError,
            (
                "Read the committed ID in another cell: "
                "chosen = flare.ui, then chosen.value."
            ),
        ),
        (
            lambda: ui.interval("span").value,
            AttributeError,
            (
                "Read the applied range in another cell: "
                "applied = span.ui, then applied.value."
            ),
        ),
        (
            lambda: ui.selection("sel.flare", source=FLARES, key="id"),
            ValueError,
            (
                "Selection name 'sel.flare': "
                "use lowercase letters, digits and underscores."
            ),
        ),
        (
            lambda: ui.link(mo.md("text"), selection=flare()),
            TypeError,
            (
                "ci.ui.link: a _md cannot publish or receive a selection. "
                "Put selection.mark(key) on the elements of your own HTML or SVG, "
                "show it directly, or use ci.ui.table."
            ),
        ),
        (
            lambda: ui.link(
                mo.ui.table(FLARES[["class"]], initial_selection=[0]),
                selection=flare(),
            ),
            ValueError,
            "ci.ui.link: the table has no 'id' column for selection 'flare'.",
        ),
        (
            lambda: ui.result("text", selection=flare()),
            TypeError,
            (
                "ci.ui.result: pass the control that this cell reads: "
                "chosen = flare.ui, then selection=chosen."
            ),
        ),
        (
            lambda: ui.table(FLARES, selection=flare().ui),
            TypeError,
            "ci.ui.table: pass selection=ci.ui.selection(...), not a SelectedID.",
        ),
        (
            lambda: ui.table(FLARES, selection=flare(), filter=ui.interval("span")),
            ValueError,
            "ci.ui.table: pass filter= and time= together.",
        ),
        (
            lambda: ui.details(FLARES[["class"]], selection=flare()),
            ValueError,
            "ci.ui.details: the data has no 'id' column.",
        ),
        (
            lambda: ui.details(FLARES, selection=flare(), columns=["nope"]),
            ValueError,
            "ci.ui.details: the data has no 'nope' column.",
        ),
        (
            lambda: ui.time_series([{"time": None, "value": 1}]),
            ValueError,
            "ci.ui.time_series: row 0 has no time.",
        ),
        (
            lambda: ui.time_series([{"time": "2026-12-10", "value": "high"}]),
            ValueError,
            "ci.ui.time_series: value='high' is not a number.",
        ),
        (
            lambda: ui.time_series([{"time": "2026-12-10", "value": ""}]),
            ValueError,
            "ci.ui.time_series: value='' is not a number.",
        ),
        (
            lambda: ui.time_series([], tolerance="0s"),
            ValueError,
            "ci.ui.time_series: tolerance must be a positive duration.",
        ),
    ],
)
def test_errors_say_what_to_change(build, error, text):
    with pytest.raises(error) as caught:
        build()
    assert str(caught.value) == text


def test_an_interval_gives_aware_utc_times():
    applied = ui.interval("span").ui
    assert applied.value is None
    commit(applied, **{"from": "2026-12-10T05:00:00.000Z", "to": "2026-12-10T06:00Z"})
    assert applied.value == (
        datetime(2026, 12, 10, 5, tzinfo=UTC),
        datetime(2026, 12, 10, 6, tzinfo=UTC),
    )
    commit(applied, **{"from": None, "to": None})
    assert applied.value is None
    commit(applied, **{"from": "2026-12-10T06:00Z", "to": "2026-12-10T05:00Z"})
    assert applied.value is None


def test_tables_filter_only_when_asked():
    sel, span = flare(), ui.interval("span")
    plain = view(ui.table(FLARES, selection=sel, columns=["class"]))
    assert plain == {
        "columns": ["class"],
        "ids": ["a", "b", "c"],
        "rows": [["C1.0"], ["M2.0"], ["X1.0"]],
        "page": 100,
    }
    filtered = view(ui.table(FLARES, selection=sel, filter=span, time="peak"))
    assert filtered["filter"] == span.spec()
    # Both spellings are one time. A missing time stays missing.
    assert filtered["times"] == [1796878800000, 1796878800000, None]
    assert filtered["rows"][1][2:] == [None, None]


def test_tables_can_show_all_matching_rows_without_pagination():
    sel, span = flare(), ui.interval("span")
    options = {"selection": sel, "filter": span, "time": "peak"}
    paged = view(ui.table(FLARES, **options))
    scrolling = view(ui.table(FLARES, **options, page_size=None))
    assert scrolling == paged | {"page": None}
    assert view(ui.table(FLARES, selection=sel, page_size=2))["page"] == 2


@pytest.mark.parametrize("page_size", [0, -1, 1.5, True, "all"])
def test_table_page_size_requires_a_positive_integer_or_none(page_size):
    with pytest.raises(ValueError, match="positive whole number or None"):
        ui.table(FLARES, selection=flare(), page_size=page_size)


def test_detail_cards_keep_headers_and_secondary_fields_out_of_the_main_facts():
    rows = [
        {
            "id": "a",
            "name": "Region <1>",
            "date": "15 Dec",
            "summary": "2 spots",
            "position": "3° south",
            "code": "Dro",
        }
    ]
    sel = ui.selection("flare", source=rows, key="id")
    shown = ui.details(
        rows,
        selection=sel,
        title="name",
        subtitle="date",
        summary="summary",
        secondary=["code"],
    )
    card = view(shown)
    assert card["presentation"] == {
        "title": "name",
        "subtitle": "date",
        "summary": "summary",
        "columns": ["position"],
        "secondary": ["code"],
    }
    assert card["rows"] == {"a": ["3° south", "Region <1>", "15 Dec", "2 spots", "Dro"]}
    assert spec(shown) == sel.spec()
    assert "Region <1>" not in shown.text
    assert "presentation" not in view(ui.details(rows, selection=sel))
    explicit = view(
        ui.details(rows, selection=sel, title="name", columns=[], secondary=["code"])
    )
    assert explicit["presentation"]["columns"] == []
    compact = ui.details(
        rows,
        selection=sel,
        title="name",
        columns=["position"],
        secondary=["code"],
        layout="compact",
    )
    assert view(compact)["presentation"]["layout"] == "compact"
    assert spec(compact) == sel.spec()
    with pytest.raises(ValueError, match="layout must be"):
        ui.details(rows, selection=sel, layout="unknown")


@pytest.mark.parametrize("options", [{"title": "absent"}, {"secondary": ["absent"]}])
def test_detail_cards_validate_presentation_columns(options):
    with pytest.raises(ValueError, match="no 'absent' column"):
        ui.details(FLARES, selection=flare(), **options)


@pytest.mark.parametrize("options", [{"title": 12}, {"secondary": "class"}])
def test_detail_cards_reject_ambiguous_presentation_options(options):
    with pytest.raises(TypeError, match="ci.ui.details:"):
        ui.details(FLARES, selection=flare(), **options)


def test_the_longest_id_fits_the_address():
    sel = flare(source=[{"id": "x" * 200}], version="v" * 200)
    assert list(sel.ids) == ["x" * 200]


@pytest.mark.parametrize("as_frame", [False, True])
def test_values_reach_the_browser_unchanged(as_frame):
    hour = timezone(timedelta(hours=-5))
    row = {
        "id": 2**53 + 1,
        "safe": 2**53 - 1,
        "below": np.int64(-(2**53) - 1),
        "km": 149597870.7,
        "ns": np.datetime64("2026-01-01T00:00", "ns"),
        "zoned": datetime(2026, 1, 1, 5, tzinfo=hour),
        "fraction": pd.Timestamp("2026-01-01T00:00:00.25Z"),
        "unset": np.datetime64("NaT", "ns"),
        "long": np.timedelta64(300_000_000_000, "ns"),
        "flag": True,
        "missing": None,
        "nan": float("nan"),
        "infinite": float("inf"),
    }
    rows = pd.DataFrame([row]) if as_frame else [row]
    sel = ui.selection("flash", source=rows, key="id")
    shown = [
        "9007199254740993",
        9007199254740991,
        "-9007199254740993",
        149597870.7,
        "2026-01-01 00:00:00 UTC",
        "2026-01-01 10:00:00 UTC",
        "2026-01-01 00:00:00.250000 UTC",
        None,
        "0 days 00:05:00",
        True,
        None,
        None,
        None,
    ]
    assert view(ui.details(rows, selection=sel))["rows"] == {str(row["id"]): shown}
    assert view(ui.table(rows, selection=sel))["rows"] == [shown[1:]]
    # A chart needs numbers, however large.
    chart = ui.time_series([{"time": "2026-01-01", "value": 2**60}])
    assert view(chart)["points"][0][1] == 2**60


def test_components_only_display_the_requested_fields_of_a_wide_frame():
    rows = FLARES.assign(unused=[{"items": [1, 2]}] * len(FLARES))
    original = rows.copy(deep=True)
    selection = flare(source=rows)
    small = rows.drop(columns="unused")
    builders = (
        lambda frame: ui.table(frame, selection=selection, columns=["class"]),
        lambda frame: ui.details(
            frame,
            selection=selection,
            columns=["peak"],
            title="class",
            secondary=["lat"],
        ),
        lambda frame: ui.solar_disk(frame, selection=selection),
        lambda frame: ui.time_series(frame.iloc[:2], time="peak", value="lat"),
    )
    for build in builders:
        assert view(build(rows)) == view(build(small))
    pd.testing.assert_frame_equal(rows, original)


def test_times_round_down_to_the_millisecond():
    rows = [{"time": pd.Timestamp("2026-01-01T00:00:00.0019Z"), "value": 1}]
    assert view(ui.time_series(rows))["points"] == [[1767225600001, 1]]


def test_column_names_can_be_numbers():
    rows = pd.DataFrame({0: ["a", "b"], 1: [1, 2], "time": ["2026-01-01"] * 2})
    sel = ui.selection("flare", source=rows, key=0)
    table = view(ui.table(rows, selection=sel))
    assert (table["columns"], table["ids"]) == (["1", "time"], ["a", "b"])
    assert table["rows"][1] == [2, "2026-01-01"]
    assert view(ui.details(rows, selection=sel))["fields"] == ["0", "1", "time"]
    # columns= picks and orders the fields. The key need not be one of them.
    picked = view(ui.details(rows, selection=sel, columns=["time", 1]))
    assert picked["fields"] == ["time", "1"]
    assert picked["rows"] == {"a": ["2026-01-01", 1], "b": ["2026-01-01", 2]}
    assert view(ui.time_series(rows, value=1))["label"] == "1"


def test_charts_mark_records_by_id_and_keep_gaps():
    flux = pd.DataFrame(
        {
            "time": pd.to_datetime(
                ["2026-12-10T02:00", "2026-12-10T01:00", "2026-12-10T03:00"]
            ),
            "value": [2.0, 1.0, float("nan")],
        }
    )
    sel = flare()
    chart = ui.time_series(flux, marker=sel.field("peak"), tolerance="90min")
    shown = view(chart)
    assert spec(chart) == sel.spec()
    start = 1796864400000
    hour = 3_600_000
    assert shown["points"] == [[start, 1], [start + hour, 2], [start + 2 * hour, None]]
    assert [key for key, _ in shown["marks"]] == ["a", "b"]
    assert shown["marks"][0][1] == shown["marks"][1][1]
    assert shown["tolerance"] == [90 * 60_000, "1 h 30 min"]
    for text, words in (("5min", "5 min"), ("90s", "1 min 30 s"), ("500ms", "0.5 s")):
        assert view(ui.time_series(flux, tolerance=text))["tolerance"][1] == words


def test_the_disk_counts_records_it_cannot_place():
    shown = view(ui.solar_disk(FLARES, selection=flare()))
    assert shown == {"pins": [["a", 10.0, 20.0]], "hidden": 2}


def test_a_component_carries_its_own_control_and_escapes_data():
    sel = flare(source=[{"id": "<b>'&\"", "x": "</ci-table>"}])
    shown = ui.table([{"id": "<b>'&\"", "x": "</ci-table>"}], selection=sel)
    assert shown.text.count("</ci-table>") == 1
    assert view(shown)["rows"] == [["</ci-table>"]]
    assert shown.text.count(sel.ui.text) == 1
    # Displayed alone it still needs the script that draws it.
    assert "<script" not in shown.text and "<script" in shown._mime_()[1]
    # Where it has no script it says what to do.
    assert "ci.ui.grid()" in re.search(r'slot="fallback">(.*?)<', shown.text)[1]


def test_a_result_names_the_choice_it_answers():
    sel = flare()
    commit(sel.ui, scope=sel.scope, id="b")
    answer = ui.result("text", selection=sel.ui)
    assert view(answer) == {"name": "flare", "seq": sel.seq, "id": "b"}


def earth(**layers):
    output = mo.Html("<iframe></iframe>")
    output.ci_layers = layers
    return output


def test_an_earth_view_links_several_selections():
    flash = ui.selection("flash", source=[{"flash_id": 1}], key="flash_id")
    storm = ui.selection("storm", source=[{"storm_id": 1}], key="storm_id")
    output = earth(flashes="flash_id", storms="storm_id")
    both = ui.link(ui.link(output, selection=flash), selection=storm)
    layers = re.findall(r'"layer":"(\w+)"', both.text)
    assert layers == ["storms", "flashes"]
    assert both.text.count("<iframe>") == 1


def test_camera_focus_is_an_explicit_earth_view_option():
    sel = flare()
    output = earth(flares="id")
    assert view(ui.link(output, selection=sel)) == {"layer": "flares"}
    assert view(ui.link(output, selection=sel, focus=True)) == {
        "layer": "flares",
        "focus": True,
    }
    with pytest.raises(TypeError, match="focus must be True or False"):
        ui.link(output, selection=sel, focus="yes")
    table = mo.ui.table(pd.DataFrame({"id": ["a", "b"]}), selection="single")
    with pytest.raises(ValueError, match="only supported for an Earth view"):
        ui.link(table, selection=sel, focus=True)


def test_an_unclear_layer_must_be_named():
    flash = ui.selection("flash", source=[{"id": 1}], key="id")
    message = "ci.ui.link: choose layer= from 'flashes', 'storms' for selection 'flash'"
    with pytest.raises(ValueError, match=re.escape(message)):
        ui.link(earth(flashes="id", storms="id"), selection=flash)
    # Only a layer with the selection's key is a choice.
    with pytest.raises(ValueError, match="no layer of this view has the key 'id'"):
        ui.link(earth(flashes="a", storms="b"), selection=flash)
    with pytest.raises(ValueError, match=re.escape("choose layer= from 'flashes' for")):
        ui.link(earth(flashes="id", storms="b"), selection=flash, layer="fires")
    with pytest.raises(ValueError, match="layer 'storms' has the key 'b', not 'id'"):
        ui.link(earth(flashes="id", storms="b"), selection=flash, layer="storms")
    named = ui.link(earth(flashes="id", storms="id"), selection=flash, layer="storms")
    assert view(named) == {"layer": "storms"}


def test_a_native_table_publishes_its_selected_row():
    rows = pd.DataFrame({"id": [5, 6], "x": [1.0, 2.0]})
    sel = ui.selection("flash", source=rows, key="id")
    empty = mo.ui.table(rows, selection="single")
    chosen = mo.ui.table(rows, selection="single", initial_selection=[1])
    assert view(ui.link(empty, selection=sel)) == {"id": None}
    assert view(ui.link(chosen, selection=sel)) == {"id": "6"}
    assert chosen.text in ui.link(chosen, selection=sel).text
