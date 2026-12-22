"""Exercise the local ASGI mount without starting a server or a Python kernel."""

import asyncio
import json
import re

from constellation_insights.cli import legacy as cli
from constellation_insights.config.catalog import PAGES


async def get(app, path, query=b""):
    # The project does not require Starlette TestClient's optional HTTP client.
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "method": "GET",
        "scheme": "http",
        "http_version": "1.1",
        "path": path,
        "root_path": "",
        "query_string": query,
        "headers": [(b"host", b"localhost:8765")],
        "server": ("localhost", 8765),
        "client": ("127.0.0.1", 1234),
    }
    messages = []

    async def receive():
        return {"type": "http.request", "body": b""}

    async def send(message):
        messages.append(message)

    await app(scope, receive, send)
    assert messages[0]["status"] == 200, path
    return b"".join(message["body"] for message in messages[1:]).decode()


def test_analysis_is_mounted_in_read_mode_with_its_own_assets(tmp_path, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORE", str(tmp_path))
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_SNAPSHOT", raising=False)
    app = cli.build_app()
    html = asyncio.run(get(app, "/analysis/", b"study=storms&storm=chaco&min=10"))
    assert "<title>Analysis · Constellation Insights</title>" in html
    assert re.search(r'"mode":\s*"read"', html)
    script = re.search(r'<script[^>]+src="\./(assets/[^"]+\.js)"', html)
    assert script
    assert asyncio.run(get(app, "/analysis/" + script[1]))
    assert "scienceHeading" in asyncio.run(get(app, "/assets/science.js"))


def test_only_served_pages_offer_analysis(tmp_path, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORE", str(tmp_path))
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_SNAPSHOT", raising=False)
    figures = cli.run_notebooks()
    monkeypatch.setattr(cli, "run_notebooks", lambda: figures)
    app = cli.build_app()
    assert '"analysisUrl":"/analysis/"' in asyncio.run(get(app, "/"))
    for key in PAGES:
        html = asyncio.run(get(app, f"/{key}/"))
        assert '"analysisUrl":"/analysis/"' in html
        # Reusing the same figure for a file export must not retain a server URL.
        assert "analysisUrl" not in figures[key].model
        assert '"analysisUrl"' not in figures[key].document(assets_url="/assets")


def test_overview_replays_the_requested_range(tmp_path, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORE", str(tmp_path))
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_SNAPSHOT", raising=False)
    app = cli.build_app()
    query = b"from=2026-12-11T10:01Z&to=2026-12-11T16:02Z"
    html = asyncio.run(get(app, "/", query))
    model, _ = json.JSONDecoder().raw_decode(html.split("initial=", 1)[1])
    assert model["kind"] == "overview" and "snapshotUrl" not in model
    replay = model["replay"]
    start, end = model["period"]["start"], model["period"]["end"]
    assert (replay["start"], replay["end"]) == (start, end)
    assert end - start == 361 * 60_000
    times = [r["time"] for layer in replay["layers"] for r in layer["rows"]]
    assert times and min(times) >= start and max(times) < end
    assert model["coverage"]["days"] == ["2026-12-11"]
    assert '"snapshotUrl":"/api/snapshot"' in asyncio.run(get(app, "/"))


def test_dashboard_follows_publication_and_supports_pins(tmp_path, monkeypatch):
    import zarr

    from constellation_insights.storage.store import repository

    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORE", str(tmp_path))
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_SNAPSHOT", raising=False)
    app = cli.build_app()
    before = json.loads(asyncio.run(get(app, "/api/snapshot")))["snapshot"]
    html = asyncio.run(get(app, "/"))
    assert before in html and '"snapshotUrl":"/api/snapshot"' in html
    session = repository().writable_session("main")
    zarr.open_group(session.store, mode="a").attrs["revision"] = 2
    after = session.commit("New revision")

    def broken_notebook():
        raise RuntimeError("render failed")

    with monkeypatch.context() as patch:
        patch.setattr(cli, "run_notebooks", broken_notebook)
        assert json.loads(asyncio.run(get(app, "/api/snapshot")))["snapshot"] == before
        assert before in asyncio.run(get(app, "/weather/"))
    assert json.loads(asyncio.run(get(app, "/api/snapshot")))["snapshot"] == after
    assert after in asyncio.run(get(app, "/weather/"))
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_SNAPSHOT", before)
    fixed = cli.build_app()
    html = asyncio.run(get(fixed, "/"))
    assert before in html and "updates.js" not in html and "snapshotUrl" not in html
