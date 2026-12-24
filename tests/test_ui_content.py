"""Content pieces, shared values and headings accept live Marimo controls."""

import ast
import subprocess
import sys
from pathlib import Path

import marimo as mo
import pytest

import constellation_insights as ci

ui = ci.ui
UI = Path(ui.__file__).parent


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
        ui.link(mo.ui.multiselect(["1"]), selection=chosen)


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
