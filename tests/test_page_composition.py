import asyncio
import json
import runpy
import shutil
from datetime import datetime
from pathlib import Path
from statistics import median

import pytest

import constellation_insights as ci
from constellation_insights.declare import load
from constellation_insights.lake import Lake
from constellation_insights.server.preview import build_preview
from constellation_insights.tree import build, resolve
from constellation_insights.validate import run

ROOT = Path(__file__).resolve().parents[1]


def request(app, path, query="", *, binary=False):
    messages = []

    async def send(message):
        messages.append(message)

    scope = {
        "type": "http",
        "method": "GET",
        "path": path,
        "query_string": query.encode(),
        "headers": [],
    }
    asyncio.run(app(scope, None, send))
    body = b"".join(message["body"] for message in messages[1:])
    return messages[0]["status"], body if binary else body.decode()


@pytest.mark.parametrize(
    "key,alias,field",
    [("fire", "detections", "frp"), ("lightning", "flashes", "energy")],
)
def test_shared_rendering(key, alias, field):
    app = build_preview(fixtures=True)
    notebook = runpy.run_path(str(ROOT / "phenomenologies" / key / "notebook.py"))[
        "app"
    ]
    _, defs = notebook.run()
    records = json.loads((ROOT / "data/samples" / f"{key}.json").read_bytes())[
        "records"
    ]
    for window in ("6h", "24h"):
        page = ci.page(key, fixtures=True, window=window)
        data = page.read(alias)
        values = [
            r["value"]
            for r in records
            if data.start <= datetime.fromisoformat(r["time"]) < data.end
        ]
        view = page.show()
        assert view.metrics.count.text == f"{len(values):,}"
        assert float(view.metrics.median.text) == pytest.approx(
            median(values), rel=1e-5
        )
        assert sum(view.panels.distribution.counts) == len(values)
        hist = ci.ui.hist(
            data,
            id="distribution",
            title=view.panels.distribution.title,
            x=field,
            bin=0.25,
            xscale="log",
        )
        assert page.show(hist).panels.distribution == view.panels.distribution
        status, html = request(app, f"/p/{key}/", f"window={window}")
        assert status == 200 and view._repr_html_() in html
        other = "fire" if key == "lightning" else "lightning"
        assert f'href="/p/{other}/?window={window}"' in html
        if window == "24h":
            assert defs["view"]._repr_html_() == view._repr_html_()


def test_pending_and_routes():
    app = build_preview()
    assert "Coverage pending" in request(app, "/p/fire/")[1]
    assert request(app, "/p/missing/")[0] == 404
    assert request(app, "/p/fire/", "window=1y")[0] == 400
    with pytest.raises(LookupError):
        ci.page("fire").read("detections")
    with pytest.raises(KeyError):
        ci.page("fire").read("flashes")


@pytest.fixture
def folder(tmp_path):
    directory = tmp_path / "phenomenologies" / "second"
    directory.mkdir(parents=True)
    shutil.copy(ROOT / "phenomenologies/fire/phenomenology.toml", directory)
    (tmp_path / "data/samples").mkdir(parents=True)
    shutil.copy(ROOT / "data/preview.toml", tmp_path / "data")
    shutil.copy(ROOT / "data/samples/fire.json", tmp_path / "data/samples")
    return directory


def test_discovery_and_shared_builder_without_exploratory_cells(folder, tmp_path):
    (folder / "notebook.py").write_text("raise AssertionError('private cell')")
    (folder / "page.py").write_text("""
import constellation_insights as ci

def build(page):
    return page.show(ci.ui.hist(page.read("detections"), id="custom",
        title="Custom layout", x="frp", xscale="log", bin=0.5))
""")
    app = build_preview(root=tmp_path, fixtures=True)
    assert "/p/second/" in request(app, "/")[1]
    view = ci.project(tmp_path, fixtures=True).page("second").show()
    assert view.panels.custom.title == "Custom layout"
    assert view._repr_html_() in request(app, "/p/second/")[1]


@pytest.mark.parametrize(
    "old,new",
    [
        ('id = "peak"', 'id = "median"'),
        ('unit = "MW"', 'unit = "K"'),
        ('x = "frp"', 'x = "temperature"'),
        ("bin = 0.25", "bni = 0.25"),
        ('window = "24h"', 'window = "30d"'),
        ("bin = 0.25", "bin = 0"),
    ],
)
def test_bad_manifest_names_file(folder, tmp_path, old, new):
    manifest = folder / "phenomenology.toml"
    manifest.write_text(manifest.read_text().replace(old, new))
    problems = run(tmp_path)
    assert [p.file for p in problems] == ["phenomenologies/second/phenomenology.toml"]


def test_the_application_tree_discovers_pages_and_notebooks(tmp_path):
    declarations, errors = load(ROOT)
    assert not errors
    tree = build(declarations, Lake(tmp_path))
    for key in ("lightning", "fire"):
        page = resolve(tree, "phenomenon", key)
        assert page["href"] == f"/p/{key}/"
        assert page["children"] == [f"n/{key}"]


def test_installed_project_selection(folder, tmp_path, monkeypatch):
    config = tmp_path / "constellation-insights.toml"
    config.write_text('[deploy]\nphenomenologies = ["second"]')
    monkeypatch.chdir(folder)
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_CONFIG", raising=False)
    view = ci.page("second", fixtures=True).show()
    assert "ci-page" in view._repr_html_()
    assert "Offline sample" in view._repr_html_()
    monkeypatch.chdir(tmp_path.parent)
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_CONFIG", str(config))
    assert list(ci.project().pages) == ["second"]
    config.write_text("[deploy]\nphenomenologies = []")
    assert not ci.project().pages
    assert request(build_preview(), "/p/second/")[0] == 404
    config.write_text('[deploy]\nphenomenologies = ["missing"]')
    with pytest.raises(ValueError, match="unknown pages"):
        ci.project()
