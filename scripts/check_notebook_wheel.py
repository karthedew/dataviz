"""Exercise the built package with project data alone, outside this checkout."""

import shutil
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def check(wheel):
    with tempfile.TemporaryDirectory() as tmp:
        workspace = Path(tmp)
        project = workspace / "science"
        config = "constellation-insights.toml"
        # A regular app needs only the declaration and a notebook.
        plain = workspace / "plain"
        plain.mkdir()
        (plain / config).write_text("""
[app]
title = "Power"
[[app.pages]]
id = "power"
title = "Power"
notebook = "power.py"
[app.state.window]
kind = "time_range"
label = "Window"
start = 2026-12-09T04:00:00Z
end = 2026-12-16T04:00:00Z
options = ["24h"]
default = "24h"
""")
        for folder in ("constellations", "phenomenologies"):
            shutil.copytree(ROOT / folder, project / folder)
        # Studio views, shared modules and data files stay beside their notebooks.
        for folder in ("phenomenologies", "shared", "soh"):
            shutil.copytree(
                ROOT / "notebooks" / folder,
                project / "notebooks" / folder,
                ignore=shutil.ignore_patterns("__pycache__", "__marimo__", ".locks"),
            )
        recipes = (ROOT / "algorithms").glob("*/algorithm.toml")
        for path in (
            config,
            "notebooks/analysis.py",
            "data/preview.toml",
            "data/samples/fire.json",
            "data/samples/lightning.json",
            "data/storms.json",
            "data/solar_events.json",
            "data/kp.json",
            "data/samples/space_weather.json",
            "data/samples/solar_wind.json",
            "data/samples/imf_bz.json",
            "data/samples/weather.json",
            "data/samples/earthquake.json",
            "data/stations.json",
            "data/volcanoes.json",
            "data/volcano_events.json",
            "algorithms/storm_detection/compute.py",
            *(recipe.relative_to(ROOT) for recipe in recipes),
        ):
            (project / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / path, project / path)
        package = workspace / "package"
        subprocess.run(
            [
                "uv",
                "pip",
                "install",
                "--python",
                sys.executable,
                "--offline",
                "--no-deps",
                "--no-cache",
                "--target",
                str(package),
                str(wheel.resolve()),
            ],
            check=True,
            cwd=workspace,
        )
        # Reuse locked dependencies without processing the editable install's .pth.
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-S",
                "-c",
                """
import sys, runpy
from pathlib import Path
sys.path.extend(sys.argv[1:])
import constellation_insights as ci
assert Path(ci.__file__).is_relative_to(sys.argv[1])
samples = {"power": [1, 2, 3, 4]}
chart = ci.ui.hist(samples, id="distribution", title="Power", x="power", bin=1)
peak = ci.ui.metric(samples, id="peak", label="Maximum", stat="max", field="power", unit="W")
html = ci.ui.dashboard("Example", chart, metrics={peak.label: peak}).text
assert "ci-page" in html and "ci-histogram" in html and "4 W" in html
picker = ci.ui.time_range(start="2026-12-09T04:00Z", end="2026-12-16T04:00Z")
assert ci.state(picker) == {"window": "24h"}
from constellation_insights.config.application import Notebook, load_app
from constellation_insights.authoring.development import starter, target
from constellation_insights.server.shell import render_shell
from constellation_insights.config.views import studio_views
plain_config = Path("plain/constellation-insights.toml")
starter(Notebook("power", "Power", plain_config.with_name("power.py")))
plain = load_app(plain_config)
assert ci.app(plain_config)
state = plain.state({"from": "2026-12-11T10:01Z", "to": "2026-12-11T16:02Z"})
page = render_shell(plain, plain.pages[0], state)
assert "bindTimeControl" in page and "ci_from=2026-12-11T10%3A01Z" in page
for module in (
    "constellation_insights.science", "constellation_insights.config.declare",
    "constellation_insights.server.imagery", "constellation_insights.geography.imagery",
    "constellation_data",
):
    prefix = module
    loaded = [name for name in sys.modules if name == prefix or name.startswith(prefix + ".")]
    assert not loaded, loaded
assert ci.places.search("Denver, Colorado").name == "Denver"
assert ci.app("science/constellation-insights.toml")
assert "icechunk" not in sys.modules and "zarr" not in sys.modules
from constellation_data.fixtures import sample
project = ci.project("science", read=sample)
view = project.page("lightning").show()
assert "ci-page" in view._repr_html_()
assert view.metrics.count.text == "875"
import os
os.chdir("science")
# Fire reads the bundled sample, so it needs no store.
fire = project.page("fire").show()
assert fire.metrics.count.text == "639"
app = runpy.run_path("notebooks/phenomenologies/fire/notebook.py")["app"]
_, defs = app.run()
assert vars(defs["view"].metrics) == vars(fire.metrics)
assert vars(defs["view"].panels) == vars(fire.panels)
assert len(defs["detection_layer"]) == len(fire.data.rows)
html = defs["observations_view"]._repr_html_()
assert html.count('class="ci-workspace"') == 1
assert 'class="ci-study"' in html and '<ci-frame' in html
assert fire.panels.distribution._repr_html_() in html
for name in ("lightning", "space_weather", "weather", "earthquake", "volcanology"):
    notebook = runpy.run_path(f"notebooks/phenomenologies/{name}/notebook.py")["app"]
    _, outputs = notebook.run()
    html = outputs["observations_view"]._repr_html_()
    assert html.count('class="ci-workspace"') == 1
    assert 'class="ci-study"' in html
    if name == "lightning":
        assert '<ci-frame' in html and '<ci-table' in html
        assert outputs["source"].flashes.sizes["obs"] > 0
        assert len(outputs["events"]) > 0
    elif name == "space_weather":
        assert '<ci-disk' in html and '<ci-space-weather-forecast' in html
        assert '<ci-planetary-kp' in html and '<ci-solar-activity' in html
        assert len(outputs["week"].kp["days"]) == 7
        assert len(outputs["flares"]) > 0
    else:
        assert '<ci-frame' in html
        for presentation in ("briefing", "bulletin"):
            report = outputs.get(presentation, outputs.get(presentation + "_view"))
            assert 'class="ci-study"' in report._repr_html_()
for module in (
    "constellation_data.storage.store", "constellation_data.storage.lake",
    "constellation_data.storage.archive", "constellation_data.storage.history",
    "constellation_data.storage.live", "constellation_data.storage.reads",
    "constellation_data.storage.polaris", "constellation_insights.config.catalog",
    "constellation_data.collection", "constellation_data.publishing",
):
    prefix = module
    loaded = [name for name in sys.modules if name == prefix or name.startswith(prefix + ".")]
    assert not loaded, loaded
assert "icechunk" not in sys.modules and "zarr" not in sys.modules
config = Path("constellation-insights.toml").resolve()
science = load_app(config)
assert science.satellites["60133"].name == "GOES-19" and len(science.layers) == 5
draft = target(config, science, "wheel_example")
starter(draft, studio=True)
assert studio_views(draft.notebook).names == ("observations",)
os.environ["CONSTELLATION_INSIGHTS_DEV_CONFIG"] = str(config)
_, defs = runpy.run_path(str(draft.notebook))["app"].run()
assert dict(defs["state"]) == dict(load_app(config).state({}).values)
print("Installed wheel renders standalone widgets and all active studies, and creates a Marimo draft")
""",
                str(package),
                sysconfig.get_path("purelib"),
            ],
            check=True,
            cwd=workspace,
        )


if __name__ == "__main__":
    check(Path(sys.argv[1]))
