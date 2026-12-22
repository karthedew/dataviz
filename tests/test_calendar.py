"""The same interval drives the globe, shared links, local controls and preferences."""

import json
import shutil
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest
from test_authoring import fetch

import constellation_insights as ci
from constellation_insights.config.application import load_app

CONFIG = Path(__file__).resolve().parents[1] / "constellation-insights.toml"
CUSTOM = {"from": "2026-12-11T10:01Z", "to": "2026-12-11T16:02Z"}


def test_custom_range_reaches_globe_and_notebook_links():
    status, _, html = fetch(ci.app(CONFIG), "/p/lightning/", urlencode(CUSTOM))
    assert status == 200
    assert "/p/fire/?from=2026-12-11T10%3A01Z&amp;to=2026-12-11T16%3A02Z" in html
    assert (
        "/notebooks/lightning/?ci_from=2026-12-11T10%3A01Z&amp;ci_to=2026-12-11T16%3A02Z"
        in html
    )
    model, _ = json.JSONDecoder().raw_decode(html.partition(" initial=")[2])
    start, end = [datetime.fromisoformat(t).timestamp() * 1000 for t in CUSTOM.values()]
    replay = model["replay"]
    assert replay["start"] == model["period"]["start"] == start
    assert replay["end"] == model["period"]["end"] == end
    layers = {layer["key"]: layer["rows"] for layer in replay["layers"]}
    assert len(layers["fire.detections"]) == 159
    assert len(layers["lightning.flashes"]) == 187
    for key in ("fire.detections", "lightning.flashes"):
        assert all(start <= row["time"] < end for row in layers[key])


def test_persist_interval_as_one_value_without_overwriting_on_get():
    app = ci.app(CONFIG)
    endpoint = "/p/fire/preferences/window/"
    status, headers, _ = fetch(app, endpoint, urlencode(CUSTOM), method="POST")
    assert status == 303
    assert headers[b"location"].decode() == "/p/fire/?" + urlencode(CUSTOM)
    cookie = headers[b"set-cookie"].decode().split(";")[0]
    assert fetch(app, "/", cookie=cookie)[1][
        b"location"
    ].decode() == "/p/overview/?" + urlencode(CUSTOM)
    assert fetch(app, "/")[1][b"location"] == b"/p/overview/?window=24h"
    _, headers, _ = fetch(app, "/", "window=3d", cookie=cookie)
    assert b"set-cookie" not in headers
    assert headers[b"location"] == b"/p/overview/?window=3d"
    _, headers, _ = fetch(app, endpoint, "window=6h", cookie=cookie, method="POST")
    assert headers[b"set-cookie"].startswith(b"ci_pref_window=6h;")
    assert (
        fetch(app, "/", cookie="ci_pref_window=invalid%2Fexpired")[1][b"location"]
        == b"/p/overview/?window=24h"
    )


@pytest.mark.parametrize(
    "params",
    [
        {"from": CUSTOM["from"]},
        {"to": CUSTOM["to"]},
        {**CUSTOM, "window": "6h"},
        {**CUSTOM, "to": "2026-12-16T04:01Z"},
        {**CUSTOM, "from": "2026-12-09T03:59Z"},
        {**CUSTOM, "from": "2026-12-11T10:01:01Z"},
        {**CUSTOM, "to": CUSTOM["from"]},
    ],
)
def test_bad_urls_are_rejected_and_do_not_save(params):
    app = ci.app(CONFIG)
    assert fetch(app, "/", urlencode(params))[0] == 400
    status, headers, _ = fetch(
        app, "/p/overview/preferences/window/", urlencode(params), method="POST"
    )
    assert status == 400
    assert b"set-cookie" not in headers


def test_plain_shell_and_other_choices_work_without_globe(tmp_path):
    fire = CONFIG.parent / "notebooks/phenomenologies/fire"
    (tmp_path / "study.py").write_bytes((fire / "notebook.py").read_bytes())
    # Fire is a Studio project, so its views come along.
    shutil.copytree(
        fire / "views", tmp_path / "views", ignore=shutil.ignore_patterns(".locks")
    )
    config = tmp_path / "app.toml"
    config.write_text("""
[app]
title = "Research"
[[app.pages]]
id = "study"
title = "Study"
notebook = "study.py"
[app.state.window]
kind = "time_range"
start = 2026-12-09T04:00:00Z
end = 2026-12-16T04:00:00Z
label = "Range"
options = ["24h"]
default = "24h"
[app.state.sensor]
label = "Sensor"
options = ["A", "B"]
default = "A"
""")
    app = load_app(config)
    state = app.state({**CUSTOM, "sensor": "B"})
    assert dict(app.select(state, "sensor", "A").values) == {**CUSTOM, "sensor": "A"}
    assert dict(app.select(state, "window", "24h").values) == {
        "window": "24h",
        "sensor": "B",
    }
    _, _, html = fetch(ci.app(config), "/p/study/", urlencode(dict(state.values)))
    assert 'id="open-time"' in html and "bindTimeControl" in html
    assert "ci_to=2026-12-11T16%3A02Z&amp;ci_sensor=B" in html
    assert "cesium.js" not in html


def test_editor_and_host_share_utc_values(monkeypatch):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_DEV_CONFIG", str(CONFIG))
    controls = ci.ui.controls()
    assert ci.state(controls) == {"window": "24h"}
    assert controls.value["window"]["from"] == datetime(2026, 12, 15, 4)
    custom = {
        k: datetime.fromisoformat(v).replace(tzinfo=None) for k, v in CUSTOM.items()
    }
    selected = {"window": "Custom", **custom}
    assert ci.state(SimpleNamespace(value=selected)) == CUSTOM
    assert ci.state(SimpleNamespace(value={"window": selected, "sensor": "B"})) == {
        **CUSTOM,
        "sensor": "B",
    }
    explicit = load_app(CONFIG).state({**CUSTOM, "from": "2026-12-11T03:01-07:00"})
    assert dict(explicit.values) == CUSTOM
