"""The application as a host: pages, sessions, shared selections and its life."""

import asyncio
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from urllib.request import Request, urlopen

import pytest
from test_authoring import fetch
from test_page_composition import request
from websockets.sync.client import connect

import constellation_insights as ci
from constellation_insights.config.application import load_app
from constellation_insights.notebook_state.session import KEY
from constellation_insights.server.application import Hosted, mount_app

ROOT = Path(__file__).resolve().parents[1]
CONFIG = """
[app]
title = "Host"
constellations = ["goes-r"]
[[app.pages]]
id = "study"
title = "Study"
notebook = "notebooks/phenomenologies/study/notebook.py"
[[app.pages]]
id = "alpha"
title = "Alpha"
notebook = "notebooks/phenomenologies/alpha/notebook.py"
[[app.pages]]
id = "beta"
title = "Beta"
notebook = "notebooks/phenomenologies/beta/notebook.py"
[app.state.window]
kind = "time_range"
start = 2026-12-09T04:00:00Z
end = 2026-12-16T04:00:00Z
label = "Time window"
options = ["6h", "24h"]
default = "24h"
persist = true
"""
NOTEBOOK = """import marimo

app = marimo.App()


@app.cell
def _():
    import marimo as mo

    import constellation_insights as ci

{body}
    return


if __name__ == "__main__":
    app.run()
"""
STUDIO = """# /// script
# requires-python = ">=3.14,<3.15"
#
# [tool.marimo-studio]
# default = "first"
# view_root = "views"
# ///

"""
PAGE = """<!doctype html><html><head><title>View</title></head>
<body><main id="app-shell"><marimo-output value="result"></marimo-output></main>
</body></html>
"""


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    root = tmp_path_factory.mktemp("host")
    shutil.copytree(ROOT / "constellations", root / "constellations")
    goes = root / "constellations/goes-r/constellation.toml"
    shared = "notebooks/soh/shared/notebook.py"
    goes.write_text(
        re.sub(r"notebooks/soh/goes_1[89]/notebook.py", shared, goes.read_text())
    )

    def write(path, text):
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)

    show = "    mo.md(f'SEEN {ci.satellite().name} {dict(ci.state())} NEES')"
    write(shared, NOTEBOOK.format(body=show))
    for name in ("alpha", "beta"):
        folder = f"notebooks/phenomenologies/{name}"
        own = f"    from {folder.replace('/', '.')} import filters\n\n"
        show = "    mo.md(f'SEEN {filters.NAME} {dict(ci.state())} NEES')"
        write(f"{folder}/notebook.py", NOTEBOOK.format(body=own + show))
        write(f"{folder}/filters.py", f'NAME = "{name}"\n')
    folder = "notebooks/phenomenologies/study"
    write(
        f"{folder}/notebook.py",
        STUDIO + NOTEBOOK.format(body="    result = mo.md('study')"),
    )
    for view in ("first", "second"):
        place = f"{folder}/views/{view}"
        write(f"{place}/view.toml", 'schema = 1\nprovider = "marimo-studio/vanilla"\n')
        write(f"{place}/index.html", PAGE)
    write("constellation-insights.toml", CONFIG)
    return root / "constellation-insights.toml"


@pytest.fixture(scope="module")
def app(project):
    return ci.app(project)


def serve(app, *requests):
    """Headers and body of each GET, from an application that has started."""

    async def get(path, query, headers):
        sent = []

        async def send(message):
            sent.append(message)

        # A browser that stays connected says nothing more after its request.
        async def receive():
            await asyncio.Event().wait()

        names = {"host": "127.0.0.1", **headers}
        scope = {
            "type": "http",
            "method": "GET",
            "scheme": "http",
            "server": ("127.0.0.1", 80),
            "path": path,
            "query_string": query,
            "headers": [(k.encode(), v.encode()) for k, v in names.items()],
        }
        await app(scope, receive, send)
        return dict(sent[0]["headers"]), b"".join(m.get("body", b"") for m in sent)

    async def run():
        async with app.router.lifespan_context(app):
            return [await get(*request) for request in requests]

    return asyncio.run(run())


def test_unknown_addresses_say_what_is_unknown(app):
    for path, text in {
        "/p/nope/": "Unknown notebook",
        "/p/study/nope/": "Unknown view",
        "/p/alpha/first/": "Unknown view",
        "/soh/1/": "Unknown satellite",
    }.items():
        assert request(app, path) == (404, text)
    status, _, text = fetch(app, "/p/alpha/preferences/nope/", method="POST")
    assert (status, text) == (404, "Unknown preference")


def test_a_satellite_without_a_notebook_has_no_page(project, tmp_path):
    root = tmp_path / "project"
    shutil.copytree(project.parent, root)
    goes = root / "constellations/goes-r/constellation.toml"
    goes.write_text(re.sub(r"(?m)^soh_notebook.*\n", "", goes.read_text(), count=1))
    app = ci.app(root / "constellation-insights.toml")
    pages = [request(app, f"/soh/{id}/") for id in ("60133", "51850")]
    (status, text), _ = sorted(pages, reverse=True)
    assert status == 404
    assert re.fullmatch(
        "No State of Health notebook is configured for GOES-1[89]", text
    )


def test_every_view_has_one_address(app):
    status, headers, _ = fetch(app, "/p/study/first/", "window=6h&sel.flare=a")
    assert status == 303
    assert headers[b"location"] == b"/p/study/?window=6h&sel.flare=a"
    page = request(app, "/p/study/second/", "window=6h")[1]
    assert "/notebooks/study/second/?ci_window=6h" in page


@pytest.mark.parametrize("page", ["/p/study/second/", "/p/study/", "/soh/60133/"])
def test_a_preference_returns_to_its_page(app, page):
    status, headers, _ = fetch(
        app,
        page + "preferences/window/",
        "window=6h&sel.flare=a&sel.flare.v=r1",
        method="POST",
    )
    assert status == 303
    expected = f"{page}?window=6h&sel.flare=a&sel.flare.v=r1"
    assert headers[b"location"].decode() == expected
    assert b"ci_pref_window=6h" in headers[b"set-cookie"]


def test_selections_reach_the_notebook_within_limits(app):
    def source(query):
        html = request(app, "/p/study/", query)[1]
        return json.loads(re.search(r'plainShell\((\{".*?\})\);', html)[1])["src"]

    assert "sel.flare=a&sel.flare.v=r1" in source("sel.flare=a&sel.flare.v=r1")
    assert "sel." not in source(f"sel.flare={'x' * 201}")
    many = "&".join(f"sel.n{n}=1" for n in range(12))
    assert source(many).count("sel.n") == 8


def test_each_page_load_has_its_own_token(app):
    tokens = {
        re.search(r"_ci_host=([\w-]+)", request(app, "/p/study/")[1])[1]
        for _ in range(2)
    }
    assert len(tokens) == 2 and all(len(token) >= 20 for token in tokens)


def test_files_for_a_sandboxed_view_are_public(app):
    for served in (app, ci.app(ROOT / "constellation-insights.toml")):
        headers, _ = serve(served, ("/assets/host.js", b"", {}))[0]
        assert headers[b"access-control-allow-origin"] == b"*"
    headers, _ = serve(app, ("/p/alpha/", b"", {}))[0]
    assert b"access-control-allow-origin" not in headers


def test_the_shared_workspace_runtime_is_mounted_before_static_files(app):
    from constellation_insights.ui.linked import runtime_bundle

    source, revision = runtime_bundle()
    headers, body = serve(
        app, ("/assets/workspace-runtime.js", f"v={revision}".encode(), {})
    )[0]
    assert body == source
    assert headers[b"cache-control"] == b"public, max-age=31536000, immutable"
    assert headers[b"access-control-allow-origin"] == b"*"


def test_the_address_of_a_mount_decides_the_session():
    seen = []

    async def record(scope, receive, send):
        seen.append(scope["meta"])

    hosted = Hosted(record, lambda path: path)
    scope = {"type": "websocket", "path": "/host/x/ws", "root_path": "/host"}
    asyncio.run(hosted({**scope, "meta": {"own": 1, KEY: "forged"}}, None, None))
    assert seen == [{"own": 1, KEY: "/x/ws"}]


def test_a_studio_mistake_names_its_notebook(project, tmp_path):
    root = tmp_path / "project"
    shutil.copytree(project.parent, root)
    notebook = root / "notebooks/phenomenologies/study/notebook.py"
    header = '# view_root = "views"\n'
    wrong = notebook.read_text().replace(header, header + "# mystery = 1\n")
    notebook.write_text(wrong)
    with pytest.raises(ValueError, match=r"study/notebook\.py: .*mystery"):
        ci.app(root / "constellation-insights.toml")


def test_a_health_preview_starts_at_its_satellite(project):
    app = mount_app(load_app(project), start="soh/51850")
    _, headers, _ = fetch(app, "/", "window=6h")
    assert headers[b"location"] == b"/soh/51850/?window=6h"
    html = request(app, "/soh/51850/")[1]
    assert "<h1>GOES-18</h1>" in html and 'data-satellite="51850"' in html


def test_a_link_inside_a_sandboxed_view_asks_the_shell(project):
    """Studio loads the other view inside its sandbox, which has no origin."""
    nested = {"sec-fetch-dest": "iframe", "sec-fetch-site": "cross-site"}
    second, token = "/notebooks/study/second/", b"_ci_host=t"
    asks = [(second, token, nested), ("/notebooks/study/", token, nested)]
    others = [
        (second, b"", nested),
        (second, token, {}),
        (second, token, {**nested, "sec-fetch-site": "same-origin"}),
        (second, token, {**nested, "sec-fetch-dest": "document"}),
    ]
    pages = [body for _, body in serve(ci.app(project), *asks, *others)]
    assert b'view: "second"' in pages[0] and b'view: "first"' in pages[1]
    for page in pages[2:]:
        assert b"ci.view.open" not in page and b"marimo-studio" in page


# The rest needs real sessions. The process starts in another folder, where nothing
# but the application can put the project on the import path.


@pytest.fixture(scope="module")
def server(project, tmp_path_factory):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    folder = tmp_path_factory.mktemp("elsewhere")
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONUNBUFFERED"] = "1"  # so the log can be read while it runs
    command = ["-m", "constellation_insights", "app", str(project)]
    with (folder / "server.log").open("w+") as log:
        process = subprocess.Popen(
            [sys.executable, *command, "--port", str(port)],
            cwd=folder,
            env=env,
            stdout=log,
            stderr=log,
        )
        try:
            deadline = time.monotonic() + 60
            while True:
                with socket.socket() as probe:
                    if probe.connect_ex(("127.0.0.1", port)) == 0:
                        break
                assert process.poll() is None and time.monotonic() < deadline
                time.sleep(0.05)
            yield f"127.0.0.1:{port}", process, folder / "server.log"
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()


def session(opened, address, path, query=""):
    """What the notebook at this address shows. Its connection stays open."""
    number = session.count = getattr(session, "count", 0) + 1
    url = f"ws://{address}{path}ws?session_id=s_{number}&{query}"
    connection = opened.enter_context(connect(url, open_timeout=30))
    deadline = time.monotonic() + 30
    while True:
        message = connection.recv(timeout=max(0.1, deadline - time.monotonic()))
        if seen := re.search(r"SEEN (.*?) NEES", str(message)):
            return seen[1].replace("&#x27;", "'")


def test_the_log_never_shows_the_frame_token(server):
    address, _, log = server
    token = "frame-token-0123456789"
    with ExitStack() as opened:
        session(opened, address, "/notebooks/alpha/", f"_ci_host={token}")
    page = f"http://{address}/notebooks/study/second/?ci_window=6h&_ci_host={token}"
    with urlopen(page, timeout=30) as response:
        assert response.status == 200
    deadline = time.monotonic() + 10
    while "GET /notebooks/study/second/" not in log.read_text():
        assert time.monotonic() < deadline
        time.sleep(0.05)
    lines = [line for line in log.read_text().splitlines() if "_ci_host=" in line]
    assert any("WebSocket" in line for line in lines)
    assert any("ci_window=6h" in line for line in lines)
    assert token not in log.read_text()


def test_sessions_know_their_own_satellite_and_modules(server):
    address, process, _ = server
    spoof = "ci_window=6h&ci_satellite=51850&satellite=51850&sel.flare=a"
    pages = {
        "/notebooks/soh/60133/": "GOES-19",
        "/notebooks/soh/51850/": "GOES-18",
        "/notebooks/alpha/": "alpha",
        "/notebooks/beta/": "beta",
    }
    with ExitStack() as opened:
        for path, name in pages.items():
            state = {"window": "6h"}
            if "/soh/" in path:
                state["satellite"] = path.split("/")[3]
            assert session(opened, address, path, spoof) == f"{name} {state}"
        # A Studio page only answers when its own lifespan has started.
        page = Request(f"http://{address}/notebooks/study/second/")
        with urlopen(page, timeout=30) as response:
            assert response.status == 200
        process.send_signal(signal.SIGINT)  # while every session is still open
        assert process.wait(timeout=20) == 0
