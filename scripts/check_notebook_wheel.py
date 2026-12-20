"""Exercise the built package with project data alone, outside this checkout."""

import shutil
import subprocess
import sys
import sysconfig
import tempfile
import tomllib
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
        pages = tomllib.loads((ROOT / config).read_text())["app"]["pages"]
        for path in (
            config,
            *(page["notebook"] for page in pages),
            "data/preview.toml",
            "data/samples/lightning.json",
            "phenomenologies/lightning/phenomenology.toml",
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
from constellation_insights.application import Notebook, load_app
from constellation_insights.development import starter, target
from constellation_insights.server.shell import render_shell
plain_config = Path("plain/constellation-insights.toml")
starter(Notebook("power", "Power", plain_config.with_name("power.py")))
plain = load_app(plain_config)
assert ci.app(plain_config)
state = plain.state({"from": "2026-12-11T10:01Z", "to": "2026-12-11T16:02Z"})
page = render_shell(plain, plain.pages[0], state)
assert "bindTimeControl" in page and "ci_from=2026-12-11T10%3A01Z" in page
for module in ("science", "declare", "store", "server.atlas", "imagery"):
    assert f"constellation_insights.{module}" not in sys.modules, module
assert ci.places.search("Denver, Colorado").name == "Denver"
assert ci.app("science/constellation-insights.toml")
assert "icechunk" not in sys.modules and "zarr" not in sys.modules
project = ci.project("science", fixtures=True)
view = project.page("lightning").show()
assert "ci-page" in view._repr_html_()
assert view.metrics.count.text == "875"
import os
os.chdir("science")
app = runpy.run_path("phenomenologies/lightning/notebook.py")["app"]
_, defs = app.run()
assert defs["view"]._repr_html_() == view._repr_html_()
config = Path("constellation-insights.toml").resolve()
draft = target(config, load_app(config), "wheel_example")
starter(draft)
os.environ["CONSTELLATION_INSIGHTS_DEV_CONFIG"] = str(config)
_, defs = runpy.run_path(str(draft.notebook))["app"].run()
assert dict(defs["state"]) == dict(load_app(config).state({}).values)
print("Installed wheel renders standalone widgets and Lightning, and creates a Marimo draft")
""",
                str(package),
                sysconfig.get_path("purelib"),
            ],
            check=True,
            cwd=workspace,
        )


if __name__ == "__main__":
    check(Path(sys.argv[1]))
