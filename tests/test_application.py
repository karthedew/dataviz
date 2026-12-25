import re
import shutil
from pathlib import Path

import marimo as mo
import pytest
from test_page_composition import request

import constellation_insights as ci
from constellation_insights.config.application import load_app

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "constellation-insights.toml"


def test_atlas_uses_the_overview_and_only_registered_notebooks():
    app = ci.app(CONFIG)
    status, page = request(app, "/p/overview/")
    assert status == 200
    assert '<main id="atlas">' in page
    assert "/assets/vendor/cesium.js?v=" in page
    assert "/assets/notebooks.js?v=" in page
    assert "/assets/navigation.js?v=" in page
    directory = page.split("</template>", 1)[0]
    assert 'data-home="/p/overview/?window=24h"' in directory
    assert 'class="ci-time-picker" data-calendar=' in directory
    assert "/assets/time-picker.css?v=" in page
    menu, satellites = (
        re.findall('data-page="([^"]+)"', part)
        for part in directory.split('<nav data-menu="satellites">')
    )
    config = load_app(CONFIG)
    assert menu == [page.id for page in config.pages]
    assert satellites == [
        f"soh/{id}" for id in config.satellites if config.satellites.notebook(id)
    ]
    assert 'data-page="lightning"' in directory and 'data-page="fire"' in directory
    assert "fleet" not in directory
    assert request(app, "/p/fleet/")[0] == 404
    assert 'aria-current="page"' not in directory
    assert set(menu) == {
        "weather",
        "lightning",
        "fire",
        "earthquake",
        "space_weather",
        "volcanology",
        "analysis",
    }
    for study in ("weather", "earthquake", "volcanology"):
        assert f"/p/{study}/" in directory
        assert request(app, f"/p/{study}/")[0] == 200


def test_routes_and_state_are_independent_of_other_tabs():
    app = ci.app(CONFIG)
    assert request(app, "/")[0] == 307
    status, page = request(app, "/p/lightning/", "window=6h")
    assert status == 200
    assert 'href="/p/fire/?window=6h"' in page
    assert 'data-src="/notebooks/lightning/?ci_window=6h" aria-current="page"' in page
    other = request(app, "/p/fire/")[1]
    assert 'data-src="/notebooks/fire/?ci_window=24h" aria-current="page"' in other
    assert "ci_window=6h" not in other
    assert request(app, "/p/lightning/", "window=1w")[0] == 400
    assert request(app, "/p/unknown/")[0] == 404


def test_second_choice_survives_window_changes_without_running_notebooks(tmp_path):
    config = tmp_path / "app.toml"
    (tmp_path / "plain.py").write_text("raise AssertionError('must not execute')")
    config.write_text("""
[app]
title = "Research"
[[app.pages]]
id = "plain"
title = "Arbitrary notebook"
notebook = "plain.py"
[app.state.window]
label = "Window"
options = ["6h", "24h"]
default = "24h"
[app.state.platform]
label = "Satellite"
options = ["GOES 18", "GOES 19"]
default = "GOES 18"
""")
    app = load_app(config)
    original = app.state({"platform": "GOES 19"})
    changed = app.select(original, "window", "6h")
    assert changed.query() == "?window=6h&platform=GOES+19"
    assert original.query() == "?window=24h&platform=GOES+19"
    with pytest.raises(ValueError):
        app.select(original, "window", "never")
    with pytest.raises(KeyError):
        app.select(original, "private", "yes")


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    """The declarations and notebooks an application is compiled from."""
    root = tmp_path_factory.mktemp("project")
    for name in ("constellations", "phenomenologies", "algorithms"):
        shutil.copytree(ROOT / name, root / name)
    for name in ("phenomenologies", "soh"):
        shutil.copytree(ROOT / "notebooks" / name, root / "notebooks" / name)
    shutil.copy(ROOT / "notebooks/analysis.py", root / "notebooks")
    return root


@pytest.mark.parametrize(
    "old,new,problem",
    [
        ('shell = "atlas"', 'shell = "unknown"', "app.shell: must be plain or atlas"),
        (
            'id = "fire"',
            'id = "fire"\ntoolbar_icon = true',
            "app.pages[1].toolbar_icon: requires an icon name",
        ),
        ('id = "fire"', 'id = "overview"', "app.pages[1].id: overview is reserved"),
        ('id = "fire"', 'id = "soh"', "app.pages[1].id: soh is reserved"),
        ('id = "fire"', 'id = "lightning"', "app.pages[1]: duplicate page"),
        (
            'default = "24h"',
            'default = "5d"',
            "app.state.window: needs unique options including its default",
        ),
        (
            "notebooks/phenomenologies/fire/notebook.py",
            "../outside.py",
            "app.pages[1].notebook: requires a Python notebook inside the project",
        ),
        (
            'label = "Time window"',
            'lable = "Time window"',
            "app.state.window: requires exactly label, options, default",
        ),
        (
            "persist = true",
            'persist = "yes"',
            "app.state.window.persist: requires true or false",
        ),
        (
            "[deploy]",
            '[app.state.satellite]\nlabel = "S"\noptions = ["A"]\ndefault = "A"\n[deploy]',
            "app.state.satellite: is reserved",
        ),
    ],
)
def test_invalid_app_declaration(project, old, new, problem):
    text = CONFIG.read_text()
    assert old in text
    config = project / "bad.toml"
    config.write_text(text)
    load_app(config)
    config.write_text(text.replace(old, new))
    with pytest.raises(ValueError) as error:
        load_app(config)
    assert f"{config}: {problem}" in str(error.value)


def test_every_problem_is_listed_at_once(tmp_path):
    config = tmp_path / "app.toml"
    config.write_text("""
[app]
title = ""
[[app.pages]]
id = "Bad"
title = "One"
notebook = "one.py"
[[app.pages]]
id = "two"
title = "Two"
notebook = "missing.py"
[app.atlas]
layers = []
[app.state.window]
kind = "calendar"
""")
    with pytest.raises(ValueError) as error:
        load_app(config)
    assert str(error.value).splitlines() == [
        f"{config}: app.title: requires text",
        f"{config}: app.state.window.kind: must be choice or time_range",
        f"{config}: app.pages[0].id: invalid page id 'Bad'",
        f"{config}: app.pages[1].notebook: requires a Python notebook inside the project",
        f'{config}: app.atlas requires shell = "atlas"',
    ]


def test_shared_selections_travel_beside_the_state():
    app = load_app(CONFIG)
    state = app.state(
        {
            "window": "6h",
            "sel.flare": "a b",
            "sel.flare.v": "r1",
            "sel.storm": "",
            "sel.storm.v": "r2",
            "sel.long": "x" * 201,
            "sel.Bad": "1",
            "sel.flash.x": "1",
            "other": "1",
        }
    )
    assert state.values == (("window", "6h"),)
    assert state.shared == (("flare", "a b"), ("flare.v", "r1"))
    assert state.query() == "?window=6h"
    assert state.query(shared=True) == "?window=6h&sel.flare=a+b&sel.flare.v=r1"
    assert state.query(notebook=True, shared=True) == (
        "?ci_window=6h&sel.flare=a+b&sel.flare.v=r1"
    )
    assert app.select(state, "window", "24h").shared == state.shared
    many = app.state({f"sel.n{i}": "x" * 200 for i in range(12)})
    assert [name for name, _ in many.shared] == [f"n{i}" for i in range(8)]
    # A name is at most 200 characters, as the host's message checks allow.
    names = app.state({"sel.a" + "b" * 199: "1", "sel.c" + "d" * 200: "1"})
    assert [len(name) for name, _ in names.shared] == [200]


def test_generic_dashboard_and_immutable_notebook_state(monkeypatch):
    assert not ci.state()
    monkeypatch.setattr(mo, "running_in_notebook", lambda: True)

    class Params:
        def to_dict(self):
            return {"ci_window": "6h", "unrelated": "abc"}

    monkeypatch.setattr(mo, "query_params", Params)
    state = ci.state()
    assert state == {"window": "6h"}
    with pytest.raises(TypeError):
        state["window"] = "24h"
    html = ci.ui.dashboard("<title>", mo.md("**Hello**"), metrics={"Count": 42}).text
    assert "&lt;title&gt;" in html and "Hello" in html and "42" in html
