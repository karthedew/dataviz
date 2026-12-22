"""The named Studio pages consume one dashboard and its selected data."""

import asyncio
import runpy
from types import SimpleNamespace

import icechunk as ic
import pytest
from marimo_studio.authoring import open_workspace

from constellation_insights.config.catalog import ROOT, routes
from constellation_insights.storage.store import Atlas
from constellation_insights.ui.plots import ASSETS

NOTEBOOKS = ROOT / "notebooks"
SCIENCE = {p for key, p in routes().items() if key != "overview"} | {
    NOTEBOOKS / "phenomenology.py"
}
HOSTS = {
    "observations": "observations_view",
    "briefing": "briefing",
    "bulletin": "bulletin",
}


@pytest.fixture(scope="module")
def atlas():
    with pytest.MonkeyPatch.context() as env:
        env.delenv("CONSTELLATION_INSIGHTS_SNAPSHOT", raising=False)
        yield Atlas(ic.Repository.create(ic.in_memory_storage()))


@pytest.mark.parametrize("notebook", sorted(SCIENCE), ids=lambda path: path.stem)
def test_studio_views_share_the_pinned_dashboard(notebook, atlas):
    app = runpy.run_path(str(notebook))["app"]
    _, definitions = app.run(defs={"atlas": atlas})
    dashboard = definitions["dashboard"]
    assert "defaultView" not in dashboard.model
    for name, variable in HOSTS.items():
        projection = definitions[variable]
        assert projection.model["defaultView"] == name
        assert projection.atlas is atlas
        assert projection.model["snapshot"] == atlas.snapshot
        assert all(
            projection.model[key] is values for key, values in dashboard.model.items()
        )


@pytest.mark.parametrize("notebook", sorted(SCIENCE), ids=lambda path: path.stem)
def test_studio_projections_are_registered_and_valid(notebook):
    async def check():
        studio = open_workspace(notebook)
        status = await studio.status()
        assert status.default_view == "observations"
        names = {view.name for view in status.views}
        assert set(HOSTS) <= names
        assert "presentation" not in names
        if notebook.stem == "earthquake":
            assert "story" in names
        for name, variable in HOSTS.items():
            html = (await studio.view(name).read("index.html")).content
            assert f'<marimo-output value="{variable}">' in html
            assert '<marimo-output value="refresh">' in html
            if notebook.stem == "volcanology":
                assert '<marimo-output value="volcano">' in html
                assert '<marimo-output value="radius">' in html
            elif notebook.stem != "phenomenology":
                assert '<marimo-output value="limit">' in html
        report = await studio.validate()
        assert report.ok, report.issues

    asyncio.run(check())


def test_weather_subset_reaches_every_studio_view(atlas):
    app = runpy.run_path(str(NOTEBOOKS / "weather.py"))["app"]
    readings = atlas.study("weather")
    _, defs = app.run(
        defs={
            "atlas": atlas,
            "limit": SimpleNamespace(value=True),
            "subset": readings.value < 0,
        }
    )
    for name in HOSTS.values():
        rows = defs[name].model["rows"]
        assert 0 < len(rows) < readings.sizes["obs"]
        assert all(row["value"] < 0 for row in rows)


def test_studio_figure_embeds_the_same_components_as_the_server(atlas):
    app = runpy.run_path(str(NOTEBOOKS / "lightning.py"))["app"]
    _, defs = app.run(defs={"atlas": atlas})
    briefing = defs["briefing"]
    assert defs["presentation"] is briefing
    html = briefing.document()
    assert '"defaultView":"briefing"' in html
    for filename in ("reports.js", "reports.css", "study-plots.js", "study-plots.css"):
        assert (ASSETS / filename).read_text() in html
    assert "function mountReport(" in html
    assert "function studyDiagnostics(" in html
    assert 'initial="lightning"' in html
