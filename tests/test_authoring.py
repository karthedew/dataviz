"""Local drafts, review checks and anonymous preferences."""

import asyncio
import runpy
import sys
from pathlib import Path

import pytest

import constellation_insights as ci
from constellation_insights import development
from constellation_insights.application import load_app

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def config(tmp_path):
    path = tmp_path / "constellation-insights.toml"
    path.write_text("""
[app]
title = "Research"
[[app.pages]]
id = "fleet"
title = "Fleet"
notebook = "fleet.py"
toolbar_icon = "satellite"
[app.state.window]
label = "Window"
options = ["6h", "24h"]
default = "24h"
persist = true
""")
    (tmp_path / "fleet.py").write_bytes((ROOT / "notebooks/fleet.py").read_bytes())
    return path


def test_new_edit_preview_register_and_check(config, monkeypatch):
    before = config.read_bytes()
    draft = config.parent / "phenomenologies/aurora/notebook.py"
    launched = []
    monkeypatch.setattr(development.os, "execve", lambda *args: launched.append(args))
    development.develop(config, "aurora")
    python, args, env = launched.pop()
    assert python == sys.executable
    assert args[1:6] == ["-m", "marimo", "edit", "--host", "127.0.0.1"]
    assert "--token" in args and "--no-sandbox" in args
    assert args[-1] == str(draft)
    assert config.read_bytes() == before

    with monkeypatch.context() as local:
        local.setenv(
            "CONSTELLATION_INSIGHTS_DEV_CONFIG",
            env["CONSTELLATION_INSIGHTS_DEV_CONFIG"],
        )
        assert ci.state() == {"window": "24h"}
        outputs, defs = runpy.run_path(str(draft))["app"].run()
        assert defs["state"] == {"window": "24h"}
        assert "24h" in outputs[-1].text

    code = draft.read_text().replace(
        "Replace this cell with your analysis.", "My aurora study"
    )
    draft.write_text(code)
    development.develop(config, "aurora")
    assert draft.read_text() == code
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: launched.append((app, kw)))
    development.develop(config, "aurora", preview=True)
    preview, options = launched.pop()
    assert options["host"] == "127.0.0.1"
    assert fetch(preview, "/p/aurora/")[0] == 200
    assert config.read_bytes() == before
    assert fetch(ci.app(config), "/p/aurora/")[0] == 404

    development.register_page(config, "aurora", 'Aurora "north"')
    page = load_app(config).pages[-1]
    assert page.title == 'Aurora "north"' and page.notebook == draft
    registered = config.read_bytes()
    development.register_page(config, "phenomenologies/aurora/notebook.py")
    assert config.read_bytes() == registered
    development.check_app(config)
    draft.write_text("print('ordinary script')")
    with pytest.raises(SystemExit):
        development.check_app(config)


def test_bad_drafts_do_not_change_project(config):
    original = config.read_bytes()
    for name in ["../outside.py", "../../bad", "bad page"]:
        with pytest.raises(ValueError):
            development.develop(config, name)
    with pytest.raises(ValueError, match="No notebook"):
        development.register_page(config, "missing")
    assert config.read_bytes() == original


def fetch(app, path, query="", *, method="GET", cookie=""):
    messages = []

    async def send(message):
        messages.append(message)

    asyncio.run(
        app(
            {
                "type": "http",
                "method": method,
                "path": path,
                "scheme": "https",
                "query_string": query.encode(),
                "headers": [(b"cookie", cookie.encode())],
            },
            None,
            send,
        )
    )
    return (
        messages[0]["status"],
        dict(messages[0]["headers"]),
        messages[1]["body"].decode(),
    )


def test_anonymous_preference_and_explicit_link(config):
    app = ci.app(config)
    endpoint = "/p/fleet/preferences/window/"
    status, headers, _ = fetch(app, endpoint, "window=6h", method="POST")
    assert status == 303
    cookie = headers[b"set-cookie"].decode().split(";")[0]
    assert headers[b"location"] == b"/p/fleet/?window=6h"
    assert fetch(app, "/", cookie=cookie)[1][b"location"] == b"/p/fleet/?window=6h"
    assert "ci_window=6h" in fetch(app, "/p/fleet/", cookie=cookie)[2]
    assert "ci_window=24h" in fetch(app, "/p/fleet/")[2]
    _, headers, html = fetch(app, "/p/fleet/", "window=24h", cookie=cookie)
    assert "ci_window=24h" in html and b"set-cookie" not in headers
    assert (
        "ci_window=24h" in fetch(app, "/p/fleet/", cookie="ci_pref_window=obsolete")[2]
    )
    assert fetch(app, endpoint, "window=forever", method="POST")[0] == 400
    assert fetch(app, "/p/fleet/preferences/other/", method="POST")[0] == 404


def test_atlas_preview_lands_on_draft_and_home_remembers_window(config, monkeypatch):
    config.write_text(config.read_text().replace("[app]", '[app]\nshell = "atlas"'))
    app = ci.app(config)
    assert fetch(app, "/")[1][b"location"] == b"/p/overview/?window=24h"
    status, headers, _ = fetch(
        app, "/p/overview/preferences/window/", "window=6h", method="POST"
    )
    assert status == 303 and headers[b"location"] == b"/p/overview/?window=6h"
    cookie = headers[b"set-cookie"].decode().split(";")[0]
    assert fetch(app, "/", cookie=cookie)[1][b"location"] == b"/p/overview/?window=6h"
    with pytest.raises(ValueError, match="reserved"):
        development.develop(config, "overview")

    launched = []
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: launched.append(app))
    development.develop(config, "aurora", preview=True)
    preview = launched.pop()
    assert fetch(preview, "/")[1][b"location"] == b"/p/aurora/?window=24h"
    directory = fetch(preview, "/p/overview/")[2]
    assert 'data-page="aurora"' in directory
    assert 'data-page="fleet" data-toolbar-icon="satellite"' in directory
    assert 'data-page="aurora"' not in fetch(app, "/p/overview/")[2]
