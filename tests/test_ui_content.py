"""Content pieces, shared values and headings accept live Marimo controls."""

import ast
import json
import re
import subprocess
import sys
from html import unescape
from pathlib import Path

import marimo as mo
import pandas as pd
import pytest

import constellation_insights as ci

ui = ci.ui
UI = Path(ui.__file__).parent


def view(component):
    return json.loads(unescape(re.search(r"data-view='([^']*)'", component.text)[1]))


def test_metrics_take_metrics_pairs_and_controls():
    control = mo.ui.number(1, 5)
    total = ui.metric({"x": [1, 2]}, id="n", label="Rows", stat="count")
    html = ui.metrics(total, ("<b>", 3, "of 4"), ("Limit", control)).text
    assert "<dt>Rows</dt><dd>2</dd>" in html
    assert "<dt>&lt;b&gt;</dt><dd>3</dd><small>of 4</small>" in html
    assert control._id in html
    with pytest.raises(TypeError, match="item 1 is a int"):
        ui.metrics(3)


def test_bars_share_one_zero_and_show_gaps():
    html = ui.bars(["a", "b", "c"], [-1, 3, None], title="T", unit="K").text
    assert "margin-left:0.00%;width:25.00%" in html
    assert "margin-left:25.00%;width:75.00%" in html
    assert "<b>—</b>" in html
    compared = ui.bars(["a"], {"One": [1], "Two": [2]}).text
    assert 'title="Two: 2"' in compared and "ci-bar-key" in compared
    with pytest.raises(ValueError, match="2 values for 1 labels"):
        ui.bars(["a"], [1, 2])
    with pytest.raises(ValueError, match="hex color"):
        ui.bars(["a"], [1], colors=["red;x"])


def test_panels_keep_controls_out_of_the_fold_button():
    action, inside = mo.ui.switch(), mo.ui.slider(1, 3)
    html = ui.panel("Title", ui.grid(ui.row(inside)), actions=[action]).text
    assert action._id in html and inside._id in html
    assert "<script" not in html  # the outer layout supplies the runtime
    folded = ui.panel("Title", inside, actions=[action], collapsed=True).text
    assert folded.startswith('<details class="ci-panel"><summary>Title</summary>')
    assert " open>" in ui.panel("Title", inside, collapsed=False).text


def test_headings_take_text_or_live_outputs():
    control = mo.ui.dropdown(["a"])
    html = ui.study(
        mo.md("**Live**"),
        ui.grid(ui.row("x")),
        subtitle=control,
        source="<source>",
        controls=[mo.ui.switch(label="Only bright")],
    )._repr_html_()
    assert "<strong>Live</strong>" in html and control._id in html
    assert "Only bright" in html and "<p>&lt;source&gt;</p>" in html
    with pytest.raises(TypeError, match="controls as a list"):
        ui.study("T", ui.grid(ui.row("x")), controls=control)


def test_bound_controls_follow_and_change_one_value():
    limit, seen = ui.value(5), []
    slider = limit.bind(mo.ui.slider, 1, 10, on_change=seen.append)
    assert slider.value == 5
    slider._update(7)
    assert (limit.value, seen) == (7, [7])
    assert limit.bind(mo.ui.number, 1, 10).value == 7
    model = ui.value("b")
    chosen = model.bind(mo.ui.dropdown, {"First": "a", "Second": "b"})
    assert (chosen.value, chosen.selected_key) == ("b", "Second")
    model.set("missing")
    with pytest.raises(ValueError, match="not one of the options"):
        model.bind(mo.ui.dropdown, {"First": "a"})


def test_any_single_value_control_can_drive_a_selection():
    chosen = ui.selection("event", source=[{"id": 1}, {"id": 2}], key="id")
    control = mo.ui.dropdown({"None": None, "Second": 2}, value="Second")
    linked = ui.link(control, selection=chosen).text
    assert "<ci-link" in linked and '{"id":"2"}' in linked.replace("&quot;", '"')
    with pytest.raises(ValueError, match="9 is not a key"):
        ui.link(mo.ui.number(value=9), selection=chosen)
    with pytest.raises(TypeError, match="list value"):
        ui.link(mo.ui.multiselect(["1"], value=["1"]), selection=chosen)


class Chart(mo.ui.number):
    """Stands in for a plotting library's control, whose value is the selected rows."""

    rows = ()

    @property
    def value(self):
        return self.rows


@pytest.mark.parametrize(
    "rows, key",
    [
        (pd.DataFrame({"id": [2, 1], "x": [5, 6]}), "2"),
        ([{"id": 1}], "1"),
        ([], None),
        (pd.DataFrame({"id": []}), None),
    ],
)
def test_an_interactive_chart_publishes_its_selected_row(rows, key):
    chosen = ui.selection("event", source=[{"id": 1}, {"id": 2}], key="id")
    chart = Chart()
    chart.rows = rows
    assert view(ui.link(chart, selection=chosen)) == {"id": key}
    chart.rows = [{"other": 1}]
    with pytest.raises(ValueError, match="no 'id' column"):
        ui.link(chart, selection=chosen)


def test_own_markup_links_by_record_key():
    chosen = ui.selection("event", source=[{"id": 'a"<'}, {"id": "b"}], key="id")
    svg = mo.Html(f"<svg><circle {chosen.mark('a"<')}/></svg>")
    linked = ui.link(svg, selection=chosen).text
    assert linked.startswith("<ci-marks") and "a&quot;&lt;" in linked
    with pytest.raises(ValueError, match="no record 'c'"):
        chosen.mark("c")
    with pytest.raises(ValueError, match="'z' is not a key"):
        ui.link(mo.Html('<i data-ci-id="z"></i>'), selection=chosen)
    with pytest.raises(ValueError, match="only supported for an Earth view"):
        ui.link(svg, selection=chosen, focus=True)


def test_bars_link_when_they_carry_keys():
    chosen = ui.selection("event", source=[{"id": 1}, {"id": 2}], key="id")
    linked = ui.link(ui.bars(["One", "Two"], [3, 4], keys=[1, 2]), selection=chosen)
    assert linked.text.count("data-ci-id=") == 2
    assert "data-ci-id" not in ui.bars(["One"], [3]).text
    with pytest.raises(ValueError, match="1 keys for 2 labels"):
        ui.bars(["One", "Two"], [3, 4], keys=[1])


def test_one_chart_draws_several_columns():
    data = {"time": ["2026-12-11", "2026-12-10"], "a": [2, 1], "b": [None, 5.0]}
    shown = view(ui.time_series(data, value={"a": "Bus A", "b": "Bus B"}, unit="V"))
    assert shown["label"] == "Bus A, Bus B" and "points" not in shown
    first, second = shown["series"]
    assert [v for _, v in first["points"]] == [1, 2]
    assert [v for _, v in second["points"]] == [5, None]
    assert first["color"] != second["color"]
    one = view(ui.time_series(data, value="a", colors="#112233"))
    assert one["color"] == "#112233" and "series" not in one
    assert "color" not in view(ui.time_series(data, value="a"))
    with pytest.raises(ValueError, match="pass 2 colors"):
        ui.time_series(data, value=["a", "b"], colors="#112233")
    with pytest.raises(ValueError, match="no 'c' column"):
        ui.time_series(pd.DataFrame(data), value=["a", "c"])


def test_public_components_never_import_data_loading():
    code = (
        "import sys, constellation_insights as ci\n"
        "[getattr(ci.ui, name) for name in ci.ui._LAZY]\n"
        "bad = [m for m in sys.modules if m.startswith(tuple("
        "f'constellation_insights.{p}' for p in ('storage', 'collection', 'publishing')))]\n"
        "assert not bad, bad"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


def test_no_ui_module_names_a_data_loading_package():
    # plots.py is the older Atlas figure module. It leaves with the readers.
    for path in set(UI.glob("*.py")) - {UI / "plots.py"}:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom):
                names = {*(node.module or "").split("."), *(a.name for a in node.names)}
                assert not names & {"storage", "collection", "publishing"}, path.name
