"""Guards for the Marimo internals the application relies on.

Marimo is pinned. Each test fails when an upgrade moves one of these, so the
change is found here and not in a browser. The live behaviour of the frontend
parts is also checked in the browser checks.
"""

import asyncio
import inspect
import re
from pathlib import Path

import marimo
import pytest
from starlette.requests import Request
from starlette.routing import Mount

from constellation_insights.notebook_state.session import KEY
from constellation_insights.ui import earth

FRONTEND = Path(marimo.__file__).parent / "_static" / "assets"
NOTEBOOK = """import marimo

app = marimo.App()


@app.cell
def _():
    return
"""


def scripts():
    return {path.name: path.read_text() for path in FRONTEND.glob("*.js")}


def test_marimo_announces_each_value_it_sends_with_its_object_id():
    # browser/state.js listens for this event on the document while it types a
    # committed selection, and so learns whether Marimo took it.
    found = scripts()
    assert any("`marimo-value-ready`" in text for text in found.values())
    announce = re.compile(
        r"document\.dispatchEvent\(\w+\.create\({[^{}]*detail:{objectId:"
    )
    assert any(announce.search(text) for text in found.values())
    # The ID it announces is the one on the control's element.
    assert any("`object-id`" in text for text in found.values())


def test_marimo_text_controls_have_an_open_shadow_root():
    # browser/state.js writes a selection into this input through the shadow root.
    text = next(t for t in scripts().values() if "tagName=`marimo-text`" in t)
    assert "this.attachShadow({mode:`open`})" in text


def test_marimo_copies_the_request_metadata_into_the_session():
    # Hosted puts the page and satellite in scope["meta"]. Notebooks read it with
    # mo.app_meta().request.meta.
    from marimo._runtime.commands import HTTPRequest

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/notebooks/soh/60133/",
        "query_string": b"",
        "headers": [(b"host", b"127.0.0.1")],
        "meta": {KEY: {"page": "soh/60133"}},
    }
    copied = HTTPRequest.from_request(Request(scope))
    assert copied.meta == {KEY: {"page": "soh/60133"}}
    assert hasattr(type(marimo.app_meta()), "request")


def test_marimo_keeps_a_session_manager_on_each_mounted_notebook(tmp_path):
    # The lifespan shuts these down, or open sessions keep the process alive.
    notebook = tmp_path / "notebook.py"
    notebook.write_text(NOTEBOOK)
    built = marimo.create_asgi_app().with_app(path="/a", root=str(notebook)).build()
    managers = [
        route.app.state.session_manager
        for route in built.routes
        if isinstance(route, Mount)
    ]
    assert managers
    for manager in managers:
        assert inspect.iscoroutinefunction(manager.shutdown)
        asyncio.run(manager.shutdown())


@pytest.fixture
def session_files(monkeypatch):
    """A session that serves virtual files, as a notebook kernel does."""
    from types import SimpleNamespace

    from marimo._runtime import context
    from marimo._runtime.virtual_file import VirtualFileRegistry
    from marimo._runtime.virtual_file.storage import (
        InMemoryStorage,
        VirtualFileStorageManager,
    )

    manager = VirtualFileStorageManager()
    before = manager._storage
    manager.storage = None
    registry = VirtualFileRegistry(storage=InMemoryStorage())
    session = SimpleNamespace(
        virtual_file_registry=registry, virtual_files_supported=True
    )
    monkeypatch.setattr(context, "get_context", lambda: session)
    yield registry
    registry.shutdown()
    manager.storage = before


def test_marimo_serves_an_earth_asset_as_a_virtual_file(session_files):
    from marimo._runtime.virtual_file.storage import VirtualFileStorageManager

    url = earth._asset("tiles.js", None)
    assert earth._asset("tiles.js", None) == url  # once per session
    # Marimo serves /@file/<length>-<name>. The view's document is a sibling.
    length, name = url.split("-", 1)
    assert session_files.has(name)
    data = (earth.ASSETS / "tiles.js").read_bytes()
    assert VirtualFileStorageManager().read(name, int(length)) == data


def test_outside_a_session_an_earth_asset_is_a_data_url():
    from marimo._runtime.context import ContextNotInitializedError, get_context

    with pytest.raises(ContextNotInitializedError):
        get_context()
    assert earth._asset("tiles.js", None).startswith("data:text/javascript;base64,")


def test_study_and_earth_reuse_one_session_asset_with_their_own_url_base(session_files):
    from constellation_insights.ui import assets

    notebook_url = assets.url("textures/stars.webp")
    iframe_url = earth._asset("textures/stars.webp", None)
    assert notebook_url == f"./@file/{iframe_url}"
    assert assets.url("textures/stars.webp") == notebook_url
    assert len(session_files.__dict__["_ci_assets"]) == 1


def test_studio_without_host_metadata_reuses_a_session_runtime(session_files):
    import re

    from marimo._runtime.virtual_file.storage import VirtualFileStorageManager

    from constellation_insights.ui import linked

    script = linked.runtime()
    (url,) = re.findall(r'<script src="([^"]+)"', script)
    assert url.startswith("./@file/")
    assert linked.runtime() == script
    length, name = url.removeprefix("./@file/").split("-", 1)
    assert (
        VirtualFileStorageManager().read(name, int(length))
        == linked.runtime_bundle()[0]
    )
    assert len(session_files.__dict__["_ci_assets"]) == 1


def test_standalone_galaxy_asset_contains_the_bundled_image():
    import base64

    from constellation_insights.ui import assets

    kind, payload = assets.url("textures/stars.webp").split(",", 1)
    assert kind == "data:image/webp;base64"
    assert base64.b64decode(payload) == assets.read("textures/stars.webp")


def test_hosted_notebooks_override_every_light_prose_colour():
    # Hosted ordinary notebooks keep Marimo's light theme on a dark page. Its
    # Markdown takes colours from these variables on .prose, so each one must be
    # set again for the dark frame, or bold text and headings stay dark.
    from constellation_insights.server.shell import NOTEBOOK_HEAD

    rule = next(
        match.group(1)
        for path in FRONTEND.glob("*.css")
        if (match := re.search(r"\.prose\{(--tw-prose-body:[^}]*)\}", path.read_text()))
    )
    light = set(re.findall(r"(--tw-prose-(?!invert)[\w-]+):", rule))
    assert {"--tw-prose-bold", "--tw-prose-headings"} <= light
    block = re.search(r"#App \.prose \{([^}]*)\}", NOTEBOOK_HEAD)
    assert block, "NOTEBOOK_HEAD has no #App .prose rule"
    assert light == set(re.findall(r"(--tw-prose-[\w-]+):", block.group(1)))
