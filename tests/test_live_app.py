"""Check the hosted snapshot handoff across an hourly publication boundary."""

import json
import re
from datetime import datetime
from html import unescape
from urllib.parse import parse_qsl, urlsplit

import icechunk as ic
import pytest
from test_page_composition import request

import constellation_insights as ci
from constellation_data import overview as host
from constellation_data.storage import store
from notebooks.shared import publication
from notebooks.shared.window import interval


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORAGE", "polaris")
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_SNAPSHOT", raising=False)
    monkeypatch.setattr(host, "_sample", lambda: pytest.fail("Used an offline sample"))
    host._document.cache_clear()
    publication._publications.cache_clear()
    yield
    host._document.cache_clear()
    publication._publications.cache_clear()


def test_missing_publication_never_seeds_or_loads_an_example(live, monkeypatch):
    monkeypatch.setattr(store.polaris, "repository", lambda name, create: None)
    app = ci.app()
    for path in ("/", "/p/fire/", "/api/snapshot"):
        status, body = request(app, path)
        assert status == 503
        assert "unavailable" in body


def test_open_frames_keep_their_pin_and_next_load_gets_new_data(live, monkeypatch):
    repo = ic.Repository.create(ic.in_memory_storage())
    first = store.ingest(repo, live=True)
    monkeypatch.setattr(store.polaris, "repository", lambda name, create: repo)
    now = [100]
    monkeypatch.setattr(host, "monotonic", lambda: now[0])
    app = ci.app()
    status, page = request(app, "/p/fire/", "window=6h")
    assert status == 200
    model = json.JSONDecoder().raw_decode(page.partition(" initial=")[2])[0]
    assert model["snapshotUrl"] == "/api/snapshot"
    assert model["snapshot"] == first and model["publication"]["live"]
    frames = re.findall(r'data-src="(/notebooks/[^"]+)"', page)
    assert len(frames) >= 6 and all(first in entry for entry in frames)
    query = dict(parse_qsl(urlsplit(unescape(frames[0])).query))
    monkeypatch.setattr(publication, "_query", lambda: query)
    start, end = interval({k[3:]: v for k, v in query.items() if k.startswith("ci_")})
    assert end == datetime.fromisoformat(model["publication"]["end"])
    assert (end - start).total_seconds() == 6 * 3600
    # A new successful publish between serving the shell and starting the frame.
    second = store.ingest(repo, live=True, source_snapshots={"nasa_firms": "updated"})
    assert first != second
    now[0] += 60
    assert json.loads(request(app, "/api/snapshot")[1])["snapshot"] == second
    assert publication.atlas().snapshot == first
    assert publication.selected(start, end).snapshot == first
    fire = next(
        layer
        for layer in model["replay"]["layers"]
        if layer["key"] == "fire.detections"
    )
    assert (
        len(fire["rows"]) == publication.selected(start, end).study("fire").sizes["obs"]
    )
    status, page = request(app, "/p/overview/", "window=6h")
    assert second in page and first not in page
    assert status == 200
    status, historic = request(
        app, "/p/weather/", "from=2026-12-15T00:00Z&to=2026-12-15T02:00Z"
    )
    assert status == 200 and "snapshotUrl" not in historic


def test_hosted_notebooks_require_valid_pins(live, monkeypatch):
    for params, error in (
        ({"_ci_host": "present"}, LookupError),
        ({"_ci_snapshot": "wrong"}, ValueError),
    ):
        monkeypatch.setattr(publication, "_query", lambda params=params: params)
        with pytest.raises(error):
            publication.atlas()


def test_legacy_remote_example_is_not_a_live_publication(live, monkeypatch):
    repo = ic.Repository.create(ic.in_memory_storage())
    store.ingest(repo, live=False)
    monkeypatch.setattr(store.polaris, "repository", lambda name, create: repo)
    app = ci.app()
    for path in ("/p/overview/", "/api/snapshot"):
        assert request(app, path)[0] == 503


def test_rollout_verifies_each_study_and_its_served_pin(live, monkeypatch, capsys):
    from io import BytesIO

    from deploy import verify

    repo = ic.Repository.create(ic.in_memory_storage())
    pin = store.ingest(repo, live=True)

    def repository(name, *, write=False, create=False):
        return repo if name == "atlas" else None  # Analysis also asks for the archive

    monkeypatch.setattr(store.polaris, "repository", repository)
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_CATALOG", "test-route")
    end = datetime.fromisoformat(store.Atlas().publication["end"])
    app = ci.app()
    # The check pins a snapshot for its own process. Undo that after this test.
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_SNAPSHOT", "")
    verify.check(end)
    assert capsys.readouterr().out.count(" OK") == 7
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_SNAPSHOT")

    def get(url, **kwargs):
        parts = urlsplit(url)
        status, body = request(app, parts.path, parts.query)
        assert status == 200
        return BytesIO(body.encode())

    original = verify.latest
    monkeypatch.setattr(verify, "urlopen", get)
    monkeypatch.setattr(verify, "latest", lambda info: original(info, end))
    verify.http()
    assert pin in capsys.readouterr().out
