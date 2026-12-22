"""SOH stays independent of science and uses the selected publication's records."""

import asyncio
import json
import runpy
import shutil
from types import SimpleNamespace

import icechunk as ic
import numpy as np
import pytest
import xarray as xr
import zarr

from constellation_insights.cli import legacy as cli
from constellation_insights.config.catalog import PAGES, ROOT, routes
from constellation_insights.science.health import collection
from constellation_insights.storage.history import RangeAtlas, publications, utc
from constellation_insights.storage.store import SAMPLES, Atlas, ingest
from constellation_insights.ui import plots


@pytest.fixture(scope="module")
def operational_atlas(tmp_path_factory):
    source = shutil.copytree(SAMPLES, tmp_path_factory.mktemp("soh") / "data")
    base = {"body": "60133", "metric": "Test temperature", "unit": "K"}
    rows = [
        {**base, "time": f"2026-12-10T{hour}:00:00Z", "value": 270 + hour}
        for hour in (11, 12, 13)
    ]
    rows.extend(
        [
            {
                "body": "60133",
                "time": "2026-12-10T12:00:00Z",
                "metric": "Test status",
                "text": "Recorded status",
            },
            {
                **base,
                "time": "2026-12-10T12:00:00Z",
                "instrument": "GLM",
                "register": "test",
                "value": 3,
            },
            {
                **base,
                "time": "2026-12-10T12:00:00Z",
                "body": "IU.ADK",
                "instrument": "SEIS",
                "value": 4,
            },
        ]
    )
    (source / "operations.json").write_text(
        json.dumps({"source_url": "https://example.org/engineering", "records": rows})
    )
    repo = ic.Repository.create(ic.in_memory_storage())
    return Atlas(repo, ingest(repo, source))


def test_soh_retains_named_body_and_instrument_history(operational_atlas):
    figure = plots.soh(operational_atlas, "60133")
    model, data = figure.model, figure.model["soh"]
    assert model["kind"] == "soh" and model["bodyId"] == "60133"
    assert model["snapshot"] == operational_atlas.snapshot
    assert "soh" not in PAGES and "soh" not in routes()
    assert len(data["rows"]) == 5
    assert {row["body"] for row in data["rows"]} == {"60133"}
    assert [
        row["value"]
        for row in data["rows"]
        if row["metric"] == "Test temperature" and not row["instrument"]
    ] == [281, 282, 283]
    text = next(row for row in data["rows"] if row.get("text"))
    assert text["text"] == "Recorded status" and text["value"] is None
    calibration = next(row for row in data["rows"] if row["instrument"])
    assert calibration["instrument"] == "GLM" and calibration["register"] == "test"
    assert all(isinstance(row["time"], int) for row in data["rows"])
    assert all("health" not in body for body in data["bodies"])
    assert all(
        "calibration" not in sensor
        for body in data["bodies"]
        for sensor in body["instruments"]
    )
    assert len(plots.soh(operational_atlas, "IU.ADK").model["soh"]["rows"]) == 1
    assert not plots.soh(operational_atlas, "54234").model["soh"]["rows"]
    with pytest.raises(KeyError, match="Unknown body"):
        plots.soh(operational_atlas, "unknown")
    # Nullable worded readings must remain strict JSON, with no NaN tokens.
    json.dumps(model, allow_nan=False)


def test_soh_range_excludes_readings_outside_selection(operational_atlas):
    atlas = operational_atlas
    selected = RangeAtlas(
        atlas.repo,
        publications(atlas),
        utc("2026-12-10T12:00Z"),
        utc("2026-12-10T13:00Z"),
    )
    model = plots.soh(selected, "60133").model
    assert len(model["soh"]["rows"]) == 3
    assert all(
        model["period"]["start"] <= row["time"] < model["period"]["end"]
        for row in model["soh"]["rows"]
    )
    assert selected.health("60133").sizes["obs"] == 2
    assert selected.calibration("60133", "GLM").sizes["obs"] == 1


def test_range_retains_legacy_readings_when_later_publication_has_no_operations():
    repo = ic.Repository.create(ic.in_memory_storage())
    session = repo.writable_session("main")
    data = xr.Dataset(
        {"value": ("obs", [3.0])},
        coords={
            "time": ("obs", [np.datetime64("2026-12-10T12:00")]),
            "body": ("obs", ["test"]),
            "instrument": ("obs", [""]),
        },
    )
    data.to_zarr(session.store, group="operations", mode="w", consolidated=False)
    before = session.commit("Legacy engineering readings")
    session = repo.writable_session("main")
    del zarr.open_group(session.store, mode="a")["operations"]
    after = session.commit("No engineering readings")
    selected = RangeAtlas(
        repo,
        {"2026-12-11T00:00Z": before, "2026-12-18T00:00Z": after},
        utc("2026-12-10"),
        utc("2026-12-18"),
    )
    readings = selected.health("test")
    assert readings.value.values.tolist() == [3]
    assert readings.text.values.tolist() == [""]


def test_soh_notebook_and_exports_share_one_history(operational_atlas):
    app = runpy.run_path(str(ROOT / "notebooks/soh/generic/notebook.py"))["app"]
    _, definitions = app.run(defs={"atlas": operational_atlas, "body_id": "IU.ADK"})
    figure = definitions["dashboard"]
    assert figure.model["bodyId"] == "IU.ADK"
    served = figure.document(assets_url="/assets")
    assert "soh.js" in served and "soh.css" in served
    assert "cesium.js" not in served
    exported = figure.document()
    pages, _ = json.JSONDecoder().raw_decode(exported.split("const pages=", 1)[1])
    textures, _ = json.JSONDecoder().raw_decode(exported.split("\ntextures=", 1)[1])
    assert {"day", "night", "stars"} <= textures.keys()
    assert "soh" not in pages["soh"]
    assert len(pages["overview"]["soh"]["rows"]) == 6
    assert pages["soh"]["bodyId"] == "IU.ADK"


async def _get(app, path, query=""):
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "method": "GET",
        "scheme": "http",
        "http_version": "1.1",
        "path": path,
        "root_path": "",
        "query_string": query.encode(),
        "headers": [(b"host", b"localhost")],
        "server": ("localhost", 80),
        "client": ("127.0.0.1", 1234),
    }
    messages = []

    async def receive():
        return {"type": "http.request", "body": b""}

    async def send(message):
        messages.append(message)

    await app(scope, receive, send)
    return messages[0]["status"], b"".join(
        message.get("body", b"") for message in messages[1:]
    ).decode()


def test_soh_route_supports_live_pinned_range_and_missing_body(
    operational_atlas, monkeypatch
):
    atlas = operational_atlas
    overview = plots.Figure(
        {"kind": "overview", "snapshot": atlas.snapshot, "soh": collection(atlas)},
        atlas=atlas,
    )
    monkeypatch.setattr(cli, "run_notebooks", lambda: {"overview": overview})
    monkeypatch.setattr(cli, "repository", lambda: atlas.repo)
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_SNAPSHOT", raising=False)
    app = cli.build_app()
    for query, expected in (
        ("poll=30", 5),
        (f"snapshot={atlas.snapshot}", 5),
        ("from=2026-12-10T12:00Z&to=2026-12-10T13:00Z", 3),
    ):
        status, html = asyncio.run(_get(app, "/soh/60133/", query))
        assert status == 200
        model, _ = json.JSONDecoder().raw_decode(html.split("initial=", 1)[1])
        assert model["bodyId"] == "60133" and len(model["soh"]["rows"]) == expected
        assert ("snapshotUrl" in model) == query.startswith("poll=")
    assert asyncio.run(_get(app, "/soh/not-a-body/"))[0] == 404
    assert asyncio.run(_get(app, "/soh/60133/", "snapshot=unavailable"))[0] == 404
    assert asyncio.run(_get(app, "/soh/60133/", "from=invalid&to=invalid"))[0] == 400


def test_failed_render_keeps_soh_and_pages_on_one_publication(monkeypatch):
    first = SimpleNamespace(
        atlas=object(),
        model={"snapshot": "original", "soh": {"rows": []}},
        document=lambda **kwargs: "original document",
    )
    monkeypatch.setattr(cli, "run_notebooks", lambda: {"overview": first})
    monkeypatch.setattr(cli, "repository", object)
    cache = cli.DashboardCache()
    original = cache.latest, cache.soh, cache.snapshot, cache.pages

    def broken(**kwargs):
        raise RuntimeError("Failed document")

    second = SimpleNamespace(
        atlas=object(),
        model={"snapshot": "next", "soh": {"rows": [{"value": 1}]}},
        document=broken,
    )
    monkeypatch.setattr(cli, "run_notebooks", lambda: {"overview": second})
    with pytest.raises(RuntimeError, match="Failed document"):
        cache.render()
    assert (cache.latest, cache.soh, cache.snapshot, cache.pages) == original
