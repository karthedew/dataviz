"""Local drafts, review checks and anonymous preferences."""

import asyncio
import os
import runpy
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

import constellation_insights as ci
from constellation_insights.__main__ import commands
from constellation_insights.authoring import development
from constellation_insights.config.application import load_app
from constellation_insights.config.views import Views, studio_views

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
    draft = config.parent / "notebooks/phenomenologies/aurora/notebook.py"
    launched = []
    monkeypatch.setattr(development.os, "execve", lambda *args: launched.append(args))
    development.develop(config, "aurora")
    python, args, env = launched.pop()
    assert python == sys.executable
    assert args[1:6] == ["-m", "marimo", "edit", "--host", "127.0.0.1"]
    assert "--token" in args and "--no-sandbox" in args
    assert args[-1] == str(draft)
    assert env["PYTHONPATH"].split(os.pathsep)[0] == str(config.parent)
    assert "CONSTELLATION_INSIGHTS_DEV_SATELLITE" not in env
    assert config.read_bytes() == before
    assert studio_views(draft) == Views(("observations",), "observations")
    view = (draft.parent / "views/observations/index.html").read_text()
    assert "<title>Aurora</title>" in view
    for name in ("controls", "observations_view"):
        assert f'<marimo-output value="{name}">' in view
    # The page is dark in every project, so Marimo's own controls must be too.
    metadata = read_pep723(draft)
    assert metadata["tool"]["marimo"]["display"]["theme"] == "dark"

    with monkeypatch.context() as local:
        local.setenv(
            "CONSTELLATION_INSIGHTS_DEV_CONFIG",
            env["CONSTELLATION_INSIGHTS_DEV_CONFIG"],
        )
        assert ci.state() == {"window": "24h"}
        outputs, defs = runpy.run_path(str(draft))["app"].run()
        assert defs["state"] == {"window": "24h"}
        assert "24h" in outputs[-1].text
        assert defs["observations_view"].text == outputs[-1].text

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
    development.register_page(config, "notebooks/phenomenologies/aurora/notebook.py")
    assert config.read_bytes() == registered
    development.check_app(config)
    draft.write_text("print('ordinary script')")
    with pytest.raises(SystemExit):
        development.check_app(config)


def read_pep723(notebook):
    lines = notebook.read_text().split("# ///")[1].splitlines()[1:]
    return tomllib.loads("\n".join(line[2:] for line in lines))


def test_a_new_study_has_a_name_that_python_can_import(config, monkeypatch):
    monkeypatch.setattr(development.os, "execve", lambda *args: None)
    folder = config.parent / "notebooks/phenomenologies"
    path = "notebooks/phenomenologies/solar-wind/notebook.py"
    for name in ("solar-wind", path, "lambda"):
        with pytest.raises(ValueError, match="such as aurora or solar_wind"):
            development.develop(config, name)
    assert not folder.exists()
    # Only an import needs the underscore. Page IDs and existing notebooks do not.
    development.develop(config, "notebooks/power-grid.py")
    development.register_page(config, "notebooks/power-grid.py")
    (folder / "solar-wind").mkdir(parents=True)
    notebook = folder / "solar-wind/notebook.py"
    notebook.write_text((config.parent / "notebooks/power-grid.py").read_text())
    development.develop(config, "solar-wind")
    development.register_page(config, "solar-wind")
    assert [page.id for page in load_app(config).pages[1:]] == [
        "power-grid",
        "solar-wind",
    ]
    # No import statement can name this folder, so the check does not suggest one.
    (folder / "solar-wind/filters.py").touch()
    notebook.write_text(notebook.read_text().replace("import marimo", "import filters"))
    with pytest.raises(ValueError) as error:
        development.check_app(config)
    assert str(error.value) == (
        f"{notebook}:1: import filters from its project path: "
        "notebooks/phenomenologies/solar-wind needs a name that Python can import first"
    )


def test_a_path_creates_an_ordinary_notebook(config, monkeypatch):
    monkeypatch.setattr(development.os, "execve", lambda *args: None)
    development.develop(config, "notebooks/power.py")
    draft = config.parent / "notebooks/power.py"
    assert draft.is_file() and studio_views(draft) is None
    assert [path.name for path in draft.parent.iterdir()] == ["power.py"]


NOTEBOOK = """import marimo

__generated_with = "0.25.2"
app = marimo.App()


@app.cell
def _():
    from notebooks.phenomenologies.{name} import filters

    chosen = filters.NAME
    return (chosen,)


if __name__ == "__main__":
    app.run()
"""


@pytest.fixture
def studies(config):
    """Two studies that both keep a filters.py."""
    folder = config.parent / "notebooks/phenomenologies"
    for name in ("alpha", "beta"):
        (folder / name).mkdir(parents=True)
        (folder / name / "filters.py").write_text(f'NAME = "{name}"\n')
        (folder / name / "notebook.py").write_text(NOTEBOOK.format(name=name))
        development.register_page(config, name)
    return folder


def test_two_studies_import_their_own_filters(studies, config, monkeypatch):
    launched = []
    monkeypatch.setattr(development.os, "execve", lambda *args: launched.append(args))
    monkeypatch.setenv("PYTHONPATH", "/elsewhere")
    development.develop(config, "alpha")
    env = launched[0][2]
    assert env["PYTHONPATH"] == os.pathsep.join([str(config.parent), "/elsewhere"])
    # One process runs both, as the application does, from an unrelated folder.
    code = """
import runpy, sys
for name in ("alpha", "beta"):
    path = f"{sys.argv[1]}/{name}/notebook.py"
    _, defs = runpy.run_path(path)["app"].run()
    assert defs["chosen"] == name
"""
    subprocess.run(
        [sys.executable, "-c", code, str(studies)], env=env, cwd="/", check=True
    )
    # Pytest finds them through the same setting as this repository.
    settings = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]
    assert settings["marimo"]["runtime"]["pythonpath"] == ["."]
    (config.parent / "pyproject.toml").write_text(
        f"[tool.pytest.ini_options]\npythonpath = "
        f"{settings['pytest']['ini_options']['pythonpath']}\n"
    )
    (config.parent / "tests").mkdir()
    (config.parent / "tests/test_filters.py").write_text("""
from notebooks.phenomenologies.alpha import filters as alpha
from notebooks.phenomenologies.beta import filters as beta

def test_names():
    assert (alpha.NAME, beta.NAME) == ("alpha", "beta")
""")
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    subprocess.run(command, cwd=config.parent, env=env, check=True)


def test_check_rejects_a_bare_import_of_a_study_module(studies, config):
    development.check_app(config)
    notebook = studies / "alpha/notebook.py"
    text = notebook.read_text()
    qualified = "from notebooks.phenomenologies.alpha import filters"
    for bare in ("import filters", "from filters import NAME"):
        notebook.write_text(text.replace(qualified, bare))
        with pytest.raises(ValueError) as error:
            development.check_app(config)
        assert str(error.value) == (
            f"{notebook}:9: import filters from its project path: {qualified}"
        )
    # A module of the study has the same problem.
    notebook.write_text(text)
    (studies / "alpha/models.py").write_text("import filters\n")
    with pytest.raises(ValueError, match=r"models\.py:1: import filters"):
        development.check_app(config)


@pytest.mark.parametrize("source", ["def broken(\n", "return 1\n"])
def test_check_rejects_nested_helper_syntax_before_marimo(
    studies, config, monkeypatch, source
):
    helper = studies / "alpha/analysis/filters.py"
    helper.parent.mkdir()
    helper.write_text(source)

    def unexpected(*args, **kwargs):
        pytest.fail("Marimo ran before the helper syntax error was reported")

    monkeypatch.setattr(development.subprocess, "run", unexpected)
    with pytest.raises(ValueError) as error:
        development.check_app(config)
    assert str(error.value).startswith(f"{helper}:1:")


def test_check_compiles_helpers_without_executing_or_marimo_checking_them(
    studies, config, monkeypatch
):
    helper = studies / "alpha/analysis/filters.py"
    helper.parent.mkdir()
    helper.write_text("raise AssertionError('helper was executed')\n")
    calls = []

    def checked(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(development.subprocess, "run", checked)
    development.check_app(config)
    assert len(calls) == 1
    assert calls[0][1:5] == ["-m", "marimo", "check", "--strict"]
    assert set(calls[0][5:]) == {
        str(config.parent / "fleet.py"),
        str(studies / "alpha/notebook.py"),
        str(studies / "beta/notebook.py"),
    }


def test_check_rejects_bare_imports_inside_nested_helper_packages(studies, config):
    folder = studies / "alpha/analysis"
    folder.mkdir()
    (folder / "filters.py").touch()
    helper = folder / "model.py"
    helper.write_text("import filters\n")
    with pytest.raises(ValueError) as error:
        development.check_app(config)
    assert str(error.value) == (
        f"{helper}:1: import filters from its project path: "
        "from notebooks.phenomenologies.alpha.analysis import filters"
    )


@pytest.fixture
def fleet(config):
    """The same project with two satellites, each with its own notebook."""
    root = config.parent
    shutil.copytree(ROOT / "constellations/goes-r", root / "constellations/goes-r")
    for name in ("goes_18", "goes_19"):
        shutil.copytree(ROOT / "notebooks/soh" / name, root / "notebooks/soh" / name)
    config.write_text(
        config.read_text().replace("[app]", '[app]\nconstellations = ["goes-r"]')
    )
    return config


def test_a_health_notebook_opens_for_its_satellite(fleet, monkeypatch, capsys):
    launched = []
    monkeypatch.setattr(development.os, "execve", lambda *args: launched.append(args))
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: launched.append(app))
    monkeypatch.setattr(
        "constellation_insights.server.application.mount_app",
        lambda app, start: (app, start),
    )
    key = "CONSTELLATION_INSIGHTS_DEV_SATELLITE"
    path = "notebooks/soh/goes_19/notebook.py"
    monkeypatch.setenv(key, "1")
    development.develop(fleet, path)
    assert launched.pop()[2][key] == "60133"
    assert "ci register" not in capsys.readouterr().out
    development.develop(fleet, "fleet")
    assert key not in launched.pop()[2]
    # An unbound draft can still be tried with a satellite.
    development.develop(fleet, "fleet", satellite="51850")
    assert launched.pop()[2][key] == "51850"

    development.develop(fleet, path, preview=True)
    app, start = launched.pop()
    assert start == "soh/60133"
    assert [page.id for page in app.pages] == ["fleet"]
    with pytest.raises(ValueError, match="Unknown satellite '1'"):
        development.develop(fleet, path, satellite="1")
    with pytest.raises(ValueError, match="not the soh_notebook of GOES-18"):
        development.develop(fleet, path, preview=True, satellite="51850")
    assert not launched


def test_a_shared_health_notebook_needs_a_satellite(fleet, monkeypatch):
    declaration = fleet.parent / "constellations/goes-r/constellation.toml"
    declaration.write_text(declaration.read_text().replace("goes_18/", "goes_19/"))
    path = "notebooks/soh/goes_19/notebook.py"
    launched = []
    monkeypatch.setattr(development.os, "execve", lambda *args: launched.append(args))
    with pytest.raises(ValueError) as error:
        development.develop(fleet, path)
    assert str(error.value) == (
        f"{path} is used by several satellites. Add --satellite <NORAD ID>."
    )
    monkeypatch.chdir(fleet.parent)
    monkeypatch.setattr(sys, "argv", ["ci", "dev", path, "--satellite", "51850"])
    commands()
    assert launched[0][2]["CONSTELLATION_INSIGHTS_DEV_SATELLITE"] == "51850"


def test_a_health_notebook_is_checked_but_never_registered(fleet, capfd):
    before = fleet.read_bytes()
    path = "notebooks/soh/goes_19/notebook.py"
    with pytest.raises(ValueError) as error:
        development.register_page(fleet, path)
    assert str(error.value) == (
        f"{path} already belongs to GOES-19. It needs no [[app.pages]] entry."
    )
    assert fleet.read_bytes() == before
    with pytest.raises(ValueError, match="soh is reserved"):
        development.develop(fleet, "soh")
    development.check_app(fleet)
    printed = capfd.readouterr().out
    assert f"/soh/60133/  GOES-19  {fleet.parent / path}" in printed
    (fleet.parent / path).write_text("print('ordinary script')")
    with pytest.raises(SystemExit):
        development.check_app(fleet)


def test_routes_name_the_other_views(config, capsys, monkeypatch):
    monkeypatch.setattr(development.os, "execve", lambda *args: None)
    development.develop(config, "aurora")
    models = config.parent / "notebooks/phenomenologies/aurora/views/models"
    models.mkdir()
    (models / "view.toml").touch()
    development.register_page(config, "aurora")
    capsys.readouterr()
    development.list_routes(config)
    lines = capsys.readouterr().out.splitlines()
    assert lines[1].startswith("/p/aurora/  Aurora  ")
    assert lines[2] == "/p/aurora/models/  Aurora, models view"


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
    config.write_text(
        config.read_text().replace(
            "[app]", '[app]\nshell = "atlas"\noverview = "constellation_data.overview"'
        )
    )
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
