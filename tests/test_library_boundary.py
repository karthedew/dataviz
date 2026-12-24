"""constellation_insights renders values. Loading them belongs to the notebooks."""

import ast
import subprocess
import sys
from pathlib import Path

import pytest

import constellation_insights as ci
from constellation_insights.config.application import load_app

LIBRARY = Path(ci.__file__).parent
LOADERS = {
    *("constellation_data", "icechunk", "zarr", "fsspec", "s3fs"),
    *("requests", "httpx", "aiohttp", "urllib.request", "http.client", "socket"),
}


def _imports(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            yield node.module
            yield from (f"{node.module}.{alias.name}" for alias in node.names)


def test_no_library_module_imports_a_loader():
    found = [
        f"{path.relative_to(LIBRARY)}: {name}"
        for path in sorted(LIBRARY.rglob("*.py"))
        for name in _imports(ast.parse(path.read_text(encoding="utf-8")))
        if any(name == part or name.startswith(part + ".") for part in LOADERS)
    ]
    assert found == []


def test_every_library_module_imports_without_the_data_package():
    code = """
import importlib, pkgutil, sys
sys.modules["constellation_data"] = None
import constellation_insights as package
for module in pkgutil.walk_packages(package.__path__, "constellation_insights."):
    if not module.name.endswith("__main__"):
        importlib.import_module(module.name)
assert not {"icechunk", "zarr"} & sys.modules.keys()
"""
    subprocess.run([sys.executable, "-c", code], check=True)


def _app(tmp_path, extra):
    (tmp_path / "study.py").write_text("import marimo\napp = marimo.App()\n")
    config = tmp_path / "constellation-insights.toml"
    config.write_text(
        f'[app]\ntitle = "T"\n{extra}\n[[app.pages]]\n'
        'id = "study"\ntitle = "Study"\nnotebook = "study.py"\n'
    )
    return config


def test_the_app_names_the_module_that_loads_the_globe(tmp_path):
    config = _app(tmp_path, 'shell = "atlas"')
    with pytest.raises(ValueError, match="app.overview: name the module"):
        ci.app(config)
    config = _app(tmp_path, 'shell = "atlas"\noverview = "my_project.globe"')
    assert load_app(config).overview == "my_project.globe"
    with pytest.raises(ValueError, match="requires the name of a Python module"):
        load_app(_app(tmp_path, 'shell = "atlas"\noverview = "../globe.py"'))
    with pytest.raises(ValueError, match='app.overview: requires shell = "atlas"'):
        load_app(_app(tmp_path, 'overview = "my_project.globe"'))


def test_a_page_shows_what_the_callers_reader_returns():
    asked = []

    def read(root, address, interval):
        asked.append(address)

    page = ci.project(LIBRARY.parents[1], read=read).page("fire")
    assert asked == ["phenomenologies/fire/merged/detections"]
    assert page.data is None
