"""Layouts accept any Marimo output and explain what a scientist got wrong."""

import base64
import hashlib
import json
import re
import subprocess
import sys
from html import unescape
from itertools import product
from types import SimpleNamespace

import marimo as mo
import pytest

import constellation_insights as ci
from constellation_insights.notebook_state import selections
from constellation_insights.ui import layout, linked, studies

ui = ci.ui


def views(html, tag):
    """The data each browser component of one kind receives."""
    return [
        json.loads(unescape(text))
        for text in re.findall(rf"<{tag}[^>]*? data-view='([^']*)'", html)
    ]


@pytest.mark.parametrize("present", list(product([False, True], repeat=3)))
def test_only_the_supplied_regions_are_rendered(present):
    names = [n for n, on in zip(("left", "main", "right"), present, strict=True) if on]
    html = ui.workspace(
        **{name: f"the {name} output" for name in names},
        grid=ui.grid(ui.row("below")),
    )._repr_html_()
    assert re.findall('class="ci-region ci-([a-z]+)"', html) == names
    assert [f"the {name} output" in html for name in names] == [True] * len(names)
    shown = f'data-regions="{" ".join(names)}"'
    assert (shown in html) == bool(names)
    assert html.count('class="ci-grid"') == 1


def test_rows_choose_their_own_columns_and_height():
    html = ui.grid(
        ui.row("a"), ui.row("b", "c", height=160), ui.row("d", "e", "f", height=90)
    )._repr_html_()
    rows = re.findall(r'ci-cols-(\d)" style="--ci-row-height:(\d+)px;', html)
    assert rows == [("1", "240"), ("2", "160"), ("3", "90")]
    assert html.count('class="ci-cell"') == 6
    assert re.findall(r"--ci-row-columns:([^\"]+)", html) == [
        "minmax(0, 1fr)",
        "minmax(0, 1fr) minmax(0, 1fr)",
        "minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1fr)",
    ]


def test_rows_choose_relative_widths_without_changing_nested_rows_or_widgets():
    slider = mo.ui.slider(0, 10, value=3)
    inner = ui.grid(ui.row("Equal one", "Equal two"))
    html = ui.grid(
        ui.row(slider, inner, columns=(3, 1)),
        ui.row("One", "Two", "Half", columns=[1, 2, 0.5]),
    )._repr_html_()
    assert re.findall(r"--ci-row-columns:([^\"]+)", html) == [
        "minmax(0, 3fr) minmax(0, 1fr)",
        "minmax(0, 1fr) minmax(0, 1fr)",
        "minmax(0, 1fr) minmax(0, 2fr) minmax(0, 0.5fr)",
    ]
    assert html.count(slider.text) == 1 and slider.value == 3
    assert html.count('class="ci-workspace"') == html.count("<script") == 1


@pytest.mark.parametrize(
    "columns, message",
    [
        ((1,), "needs 2 positive relative widths"),
        ((1, 2, 3), "needs 2 positive relative widths"),
        ("3 1", "needs 2 positive relative widths"),
        (3, "needs 2 positive relative widths"),
        *(
            ((1, value), "finite positive numbers")
            for value in (0, -1, True, "1fr", float("inf"), float("nan"))
        ),
    ],
)
def test_row_width_errors_identify_the_row(columns, message):
    with pytest.raises(ValueError, match=f"Grid row 2 .*{message}"):
        ui.grid(ui.row("First"), ui.row("Second", "Third", columns=columns))


def test_assets_appear_once_for_nested_layouts():
    inner = ui.grid(ui.row("inner"))
    html = ui.workspace(
        main=ui.workspace(left="deep"), right=inner, grid=ui.grid(ui.row(inner))
    )._repr_html_()
    counts = [html.count(x) for x in ("<style>", "<script", 'class="ci-workspace"')]
    assert counts == [1, 1, 1]
    assert html.count("inner") == 2
    assert "cdn" not in html and "https://" not in html


def test_hosted_workspaces_reuse_the_same_runtime_as_standalone_exports(monkeypatch):
    session = {}
    monkeypatch.setattr(
        mo,
        "app_meta",
        lambda: SimpleNamespace(
            request=SimpleNamespace(meta={"constellation_insights": session})
        ),
    )
    rows = [{"id": "a", "value": 1}]
    selected = ui.selection("reading", source=rows, key="id")
    component = ui.details(rows, selection=selected)
    output = ui.workspace(main=ui.grid(ui.row(component)))
    standalone = output._repr_html_()
    (encoded,) = re.findall(
        r'<script src="data:text/javascript;base64,([^"]+)"', standalone
    )
    session["assets"] = "/scoped/assets"
    hosted = output._repr_html_()
    assert hosted.count('<script src="/scoped/assets/workspace-runtime.js?v=') == 1
    assert "data:text/javascript" not in hosted
    assert views(hosted, "ci-details") == views(standalone, "ci-details")
    source, revision = linked.runtime_bundle()
    assert source == base64.b64decode(encoded)
    assert revision == hashlib.sha256(source).hexdigest()[:12]
    assert f'workspace-runtime.js?v={revision}"' in hosted
    assert len(standalone) - len(hosted) > len(encoded) * 0.95
    assert f"/scoped/assets/workspace-runtime.js?v={revision}" in component._mime_()[1]
    # The process may serve several notebooks and exports. Host selection must
    # not be cached along with the immutable assembled script.
    session.clear()
    assert output._repr_html_() == standalone


def test_native_widgets_keep_their_identity_and_value():
    slider = mo.ui.slider(0, 10, value=3)
    html = ui.workspace(left=mo.vstack([slider]), grid=ui.grid(ui.row(slider)))
    assert html._repr_html_().count(slider.text) == 2
    assert slider.value == 3


@pytest.mark.parametrize(
    "arrange",
    [
        lambda output: ui.workspace(areas={"scene": output}),
        lambda output: ui.workspace(main=output),
        lambda output: ui.grid(ui.row(output)),
    ],
)
def test_region_presentation_preserves_widgets_in_every_layout(arrange, address):
    address(_ci_host="region-host")
    slider = mo.ui.slider(0, 10, value=3)
    presentation = ui.region(slider, framed=False, min_height=740)
    assert presentation.output is slider
    html = arrange(presentation)._repr_html_()
    assert html.count(slider.text) == 1 and slider.value == 3
    assert "ci-unframed ci-sized" in html
    assert "--ci-region-min-height:740px" in html
    assert html.count('class="ci-workspace"') == html.count("data-host=") == 1
    assert html.count("<script") == 1


def test_region_can_wrap_a_nested_layout_without_a_second_runtime():
    inner = ui.grid(ui.row("A", "B"))
    html = ui.workspace(areas={"plots": ui.region(inner, framed=False)})._repr_html_()
    assert html.count('class="ci-grid"') == 1
    assert html.count('class="ci-workspace"') == html.count("<script") == 1


def test_compact_minimum_height_is_explicit_and_preserves_the_original_output():
    slider = mo.ui.slider(0, 10, value=3)
    region = ui.region(slider, min_height=880, compact_min_height=620)
    assert region.output is slider
    assert (region.min_height, region.compact_min_height) == (880, 620)
    html = ui.workspace(main=region)._repr_html_()
    assert "--ci-region-min-height:880px" in html
    assert "--ci-region-compact-min-height:620px" in html
    assert html.count(slider.text) == 1 and slider.value == 3
    default = ui.workspace(main=ui.region(slider, min_height=880))._repr_html_()
    assert re.search(r'<section[^>]*style="([^\"]*)"', default)[1] == (
        "--ci-region-min-height:880px"
    )


@pytest.mark.parametrize("height", [0, -10, 1.5, True, "740px"])
@pytest.mark.parametrize("name", ["min_height", "compact_min_height"])
def test_region_rejects_invalid_minimum_heights(height, name):
    with pytest.raises(ValueError, match="positive whole number of CSS pixels"):
        ui.region("Scene", **{name: height})


def test_compact_minimum_requires_a_minimum_for_wider_screens():
    with pytest.raises(ValueError, match="requires min_height for wider screens"):
        ui.region("Scene", compact_min_height=620)


def test_region_rejects_missing_outputs_and_ambiguous_frame_options():
    with pytest.raises(ValueError, match="None cannot fill a region"):
        ui.region(None)
    with pytest.raises(TypeError, match="True or False"):
        ui.region("Scene", framed="false")
    with pytest.raises(TypeError, match="Set its options once"):
        ui.region(ui.region("Scene"))


def test_study_reuses_the_hosted_galaxy_asset(monkeypatch):
    monkeypatch.setattr(studies, "context", lambda: {"assets": "/assets"})
    html = ui.study("Solar activity", ui.workspace(main="Scene"))._repr_html_()
    assert "/assets/textures/stars.webp?v=" in html
    assert "--ci-star-map:url(" in html
    assert "data:image/webp" not in html
    assert 'class="ci-study-emblem"' in html


def test_study_icon_is_bundled_and_independent_of_host_metadata(monkeypatch):
    monkeypatch.setattr(studies, "context", lambda: None)
    scene = ui.workspace(main="Scene")
    html = ui.study("Fire & Ice", scene, icon="flame")._repr_html_()
    assert 'class="ci-study-icon"' in html
    assert "<h1>Fire &amp; Ice</h1>" in html
    assert 'class="ci-study-emblem"' not in html
    with pytest.raises(ValueError, match="bundled icon"):
        ui.study("Fire", scene, icon="<path/>")


def test_wide_study_sidebar_is_opt_in():
    layout = ui.workspace(main="Map", right="Events")
    assert (
        '<article class="ci-study" data-wide-sidebar'
        not in ui.study("Default", layout)._repr_html_()
    )
    wide = ui.study("Wide", layout, wide_sidebar=True)
    assert '<article class="ci-study" data-wide-sidebar' in wide._repr_html_()
    with pytest.raises(TypeError, match="wide_sidebar"):
        ui.study("Invalid", layout, wide_sidebar="yes")


def test_named_areas_span_rows_and_columns_in_template_reading_order():
    slider = mo.ui.slider(0, 10, value=3)
    html = ui.workspace(
        areas={
            "notes": "Notes",
            "scene": slider,
            "forecast": "Forecast",
            "plot": "Plot",
        },
        template=[
            "forecast forecast forecast",
            "scene scene notes",
            "scene scene plot",
        ],
        columns=(2, 1, 1.5),
    )._repr_html_()
    assert re.findall(r'data-area="([^"]+)"', html) == [
        "forecast",
        "scene",
        "notes",
        "plot",
    ]
    assert (
        '--ci-area-template:"forecast forecast forecast" "scene scene notes" "scene scene plot"'
        in unescape(html)
    )
    assert "--ci-area-columns:minmax(0, 2fr) minmax(0, 1fr) minmax(0, 1.5fr)" in html
    assert html.count(slider.text) == 1
    assert slider.value == 3
    assert 'class="ci-region ci-area" data-area="scene"' in html
    assert "ci-scene" not in html


def test_named_areas_can_stack_without_a_template_and_leave_gaps():
    stacked = ui.workspace(
        areas={"forecast": "Forecast", "scene": "Scene"}
    )._repr_html_()
    assert '--ci-area-template:"forecast" "scene"' in unescape(stacked)
    assert "--ci-area-columns:minmax(0, 1fr)" in stacked
    gap = ui.workspace(
        areas={"forecast": "Forecast", "scene": "Scene"},
        template=["forecast .", "scene scene"],
    )._repr_html_()
    assert re.findall(r'data-area="([^"]+)"', gap) == ["forecast", "scene"]


def test_named_areas_keep_one_runtime_host_and_shared_state(address):
    address(_ci_host="host-token")
    html = ui.workspace(
        areas={
            "forecast": "Forecast",
            "main": ui.workspace(main="Scene"),
            "plots": ui.grid(ui.row("Flux", "Particles")),
        },
        template=["forecast forecast", "main plots"],
        share={"region": ("42", "r1")},
    )._repr_html_()
    assert [
        html.count(x)
        for x in ("<style>", "<script", 'class="ci-workspace"', "data-host")
    ] == [1, 1, 1, 1]
    assert views(html, "ci-share") == [
        {"values": {"region": ["42", "r1"]}, "outdated": []}
    ]
    assert 'class="ci-region ci-area ci-main" data-area="main"' in html


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"areas": {}}, "nonempty mapping"),
        ({"areas": ["scene"]}, "nonempty mapping"),
        ({"areas": {"scene": None}}, "is None"),
        ({"areas": {"bad name": "Scene"}}, "not a valid name"),
        ({"areas": {"none": "Scene"}}, "not a valid name"),
        ({"areas": {'scene";color:red': "Scene"}}, "not a valid name"),
        ({"areas": {"scene": "Scene"}, "template": "scene"}, "list of rows"),
        ({"areas": {"scene": "Scene"}, "template": []}, "list of rows"),
        ({"areas": {"scene": "Scene"}, "template": [""]}, "row 1 needs"),
        ({"areas": {"scene": "Scene"}, "template": [1]}, "row 1 needs"),
        (
            {"areas": {"scene": "Scene"}, "template": ["scene .", "scene"]},
            "same number",
        ),
        (
            {"areas": {"scene": "Scene"}, "template": ["scene notes"]},
            "unknown areas: notes",
        ),
        (
            {"areas": {"scene": "Scene", "notes": "Notes"}, "template": ["scene"]},
            "missing from the template: notes",
        ),
        (
            {"areas": {"scene": "Scene"}, "template": ["scene scene", "scene ."]},
            "one rectangle",
        ),
        ({"areas": {"scene": "Scene"}, "template": ["scene . scene"]}, "one rectangle"),
        (
            {"areas": {"scene": "Scene"}, "columns": (1, 1)},
            "needs 1 positive relative widths",
        ),
        *(
            (
                {"areas": {"scene": "Scene"}, "columns": (width,)},
                "finite positive numbers",
            )
            for width in (0, -1, True, "1fr", float("inf"), float("nan"))
        ),
        ({"areas": {"scene": "Scene"}, "main": "Other"}, "not both"),
        ({"template": ["scene"]}, "require areas"),
    ],
)
def test_named_area_errors_explain_the_invalid_layout(kwargs, message):
    with pytest.raises(ValueError, match=message):
        ui.workspace(**kwargs)


@pytest.mark.parametrize(
    "build, error, text",
    [
        (
            lambda: ui.grid(ui.row("a"), ui.row("a", mo.md("b"), 3, [4])),
            ValueError,
            (
                "Grid row 2 has 4 outputs (str, _md, int, list). "
                "Use one to three outputs in each ci.ui.row()."
            ),
        ),
        (
            lambda: ui.grid(ui.row("a"), ui.row()),
            ValueError,
            "Grid row 2 has no outputs. Use one to three outputs in each ci.ui.row().",
        ),
        (
            lambda: ui.grid(ui.row("a", None)),
            ValueError,
            (
                "Grid row 1, output 2 is None. "
                "Return the output from its cell or remove it."
            ),
        ),
        *(
            (
                lambda height=height: ui.grid(ui.row("a", height=height)),
                ValueError,
                (
                    f"Grid row 1 has height={height!r}. "
                    "Use a positive whole number of CSS pixels."
                ),
            )
            for height in (-2, 0, 1.5, True, "240")
        ),
        (
            lambda: ui.grid("a"),
            TypeError,
            "Grid row 1 is a str. Wrap its outputs in ci.ui.row().",
        ),
        (
            lambda: ui.grid(),
            ValueError,
            "ci.ui.grid() needs at least one ci.ui.row().",
        ),
        (
            lambda: ui.workspace(),
            ValueError,
            "ci.ui.workspace() needs at least one of left, main, right or grid.",
        ),
        (
            lambda: ui.workspace(main="a", grid=ui.row("a")),
            TypeError,
            "Pass grid=ci.ui.grid(ci.ui.row(...)).",
        ),
        (
            lambda: ui.workspace(main="a", share={"model": 3}),
            TypeError,
            "ci.ui.workspace share: model is a int. Use text or None.",
        ),
        (
            lambda: ui.open_view("models", label="Go", values={"model": "x" * 201}),
            ValueError,
            "ci.ui.open_view: model needs 1 to 200 characters, not 201.",
        ),
        (
            lambda: ui.open_view("../models", label="Go"),
            ValueError,
            "ci.ui.open_view: '../models' is not the name of a view folder.",
        ),
    ],
)
def test_errors_name_the_place_and_the_fix(build, error, text):
    with pytest.raises(error) as caught:
        build()
    assert str(caught.value) == text


@pytest.fixture
def address(monkeypatch):
    """Run as a notebook whose frame address has these query values."""

    def visit(**query):
        params = type("Query", (dict,), {"to_dict": lambda q: dict(q)})(query)
        for module in (layout, selections):
            monkeypatch.setattr(module.mo, "running_in_notebook", lambda: True)
            monkeypatch.setattr(module.mo, "query_params", lambda: params)

    return visit


def test_the_host_token_is_only_in_the_outermost_markup(address):
    nested = ui.workspace(main=ui.workspace(left="a"))
    assert "data-host" not in nested._repr_html_()
    address(_ci_host='a"b<c')
    html = nested._repr_html_()
    assert html.count("data-host") == 1
    assert 'class="ci-workspace" data-host="a&quot;b&lt;c"' in html


def test_shared_values_come_from_the_address(address):
    options = ["baseline", "bright"]
    assert ui.shared("model", "baseline", options) == "baseline"
    address(**{"sel.model": "bright"})
    assert ui.shared("model", "baseline", options) == "bright"
    assert ui.shared("other", "baseline") == "baseline"
    # Marimo widgets encode a str subclass as an object.
    assert type(ui.shared("model", "baseline")) is str
    address(**{"sel.model": "removed"})
    assert ui.shared("model", "baseline", options) == "baseline"


def test_a_link_made_with_another_version_is_reported(address):
    def outdated(share):
        return views(ui.workspace(main="a", share=share)._repr_html_(), "ci-share")[0]

    address(**{"sel.model": "bright", "sel.model.v": "1"})
    assert outdated({"model": ("bright", "1")})["outdated"] == []
    assert outdated({"model": ("bright", "2")}) == {
        "values": {"model": ["bright", "2"]},
        "outdated": ["model"],
    }
    # The reader has since picked another model.
    assert outdated({"model": ("baseline", "2")})["outdated"] == []
    # After a new time range the browser renews the version instead of warning.
    address(**{"sel.model": "bright", "sel.model.v": "1", "_ci_carried": "1"})
    assert outdated({"model": ("bright", "2")}) == {
        "values": {"model": ["bright", "2"]},
        "outdated": ["model"],
        "carried": True,
    }


def test_opening_a_view_can_clear_a_value():
    values = {"model": "bright", "flash": ("7", "r1"), "storm": None}
    button = ui.open_view("models", label="Use <this>", values=values)
    assert views(button.text, "ci-open") == [
        {
            "view": "models",
            "label": "Use <this>",
            "values": {
                "model": ["bright", None],
                "flash": ["7", "r1"],
                "storm": [None, None],
            },
        }
    ]


@pytest.mark.parametrize("module", ["layout", "selections", "linked", "components"])
def test_importing_a_module_never_hides_a_function(module):
    home = "notebook_state" if module == "selections" else "ui"
    code = f"""
import constellation_insights.{home}.{module}
import constellation_insights as ci
names = [n for n, home in ci.ui._LAZY.items() if home != "earth"]
assert all(callable(getattr(ci.ui, n)) for n in names), names
ci.ui.interval("span")
ci.ui.selection("flare", source=[{{"id": 1}}], key="id")
"""
    subprocess.run([sys.executable, "-c", code], check=True)
    assert module not in ui._LAZY


def test_unknown_names_are_attribute_errors():
    with pytest.raises(AttributeError, match="no attribute 'workspaces'"):
        ui.workspaces  # noqa: B018
