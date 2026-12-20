from pathlib import Path

import marimo as mo
import pytest
from test_page_composition import request

import constellation_insights as ci
from constellation_insights.application import load_app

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
    assert directory.count("data-page=") == 2
    assert 'data-page="lightning"' in directory and 'data-page="fire"' in directory
    assert "fleet" not in directory
    assert request(app, "/p/fleet/")[0] == 404
    assert 'aria-current="page"' not in directory
    assert "/p/weather/" not in directory
    assert request(app, "/p/weather/")[0] == 404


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


@pytest.mark.parametrize(
    "change",
    [
        ('shell = "atlas"', 'shell = "unknown"'),
        ('id = "fire"', 'id = "fire"\ntoolbar_icon = true'),
        ('id = "fire"', 'id = "overview"'),
        ('id = "fire"', 'id = "lightning"'),
        ('default = "24h"', 'default = "5d"'),
        ("phenomenologies/fire/notebook.py", "../outside.py"),
        ('label = "Time window"', 'lable = "Time window"'),
    ],
)
def test_invalid_app_declaration(tmp_path, change):
    for page in load_app(CONFIG).pages:
        target = tmp_path / page.notebook.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.touch()
    config = tmp_path / "bad.toml"
    config.write_text(CONFIG.read_text().replace(*change))
    with pytest.raises(ValueError, match="bad.toml"):
        load_app(config)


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
