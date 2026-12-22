"""Regional and monthly imagery stay on the app origin."""

import sqlite3
from contextlib import closing

import pytest
from starlette.requests import Request
from starlette.routing import Match

from constellation_insights.geography import imagery
from constellation_insights.server.imagery import routes


@pytest.fixture(autouse=True)
def imagery_environment(monkeypatch):
    for key in ("MBTILES", "BLUE_MARBLE", "IMAGERY", "ATTRIBUTION"):
        monkeypatch.delenv(f"CONSTELLATION_INSIGHTS_{key}", raising=False)


@pytest.fixture
def regional(tmp_path, monkeypatch):
    path = tmp_path / "Denver #1.mbtiles"
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_MBTILES", str(path))
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE metadata(name TEXT, value TEXT);
            CREATE TABLE tiles(zoom_level INTEGER, tile_column INTEGER,
                               tile_row INTEGER, tile_data BLOB);
            INSERT INTO metadata VALUES
                ('bounds','-105.1,39.6,-104.9,39.8'), ('format','png'),
                ('minzoom','8'), ('maxzoom','16'),
                ('attribution','City <test> & County');
            INSERT INTO tiles VALUES(8,53,158,x'89504E47');
        """)
    return path


def test_local_requires_explicit_opt_in():
    assert imagery.configuration(served=True) is None
    assert imagery.configuration(served=False) is None
    assert imagery.blue_marble(served=True) is None
    assert routes() == []


def test_local_configuration_and_disconnected_exports(regional):
    assert imagery.configuration(served=True) == {
        "url": "/imagery/{z}/{x}/{y}",
        "bounds": (-105.1, 39.6, -104.9, 39.8),
        "minZoom": 8,
        "maxZoom": 16,
        "credit": "City &lt;test&gt; &amp; County",
    }
    assert imagery.configuration(served=False) == {"url": None}


def test_hybrid_preserves_the_archive_and_allows_global_detail(regional, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_IMAGERY", "hybrid")
    config = imagery.configuration(served=True)
    assert config["online"] is True
    assert config["url"] == "/imagery/{z}/{x}/{y}"
    assert config["maxZoom"] == 16
    assert imagery.configuration(served=False) == {"url": None}


def test_invalid_archive_mode_reports_the_setting(regional, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_IMAGERY", "hybird")
    with pytest.raises(ValueError, match="CONSTELLATION_INSIGHTS_IMAGERY"):
        imagery.configuration(served=True)


def test_app_serves_the_archive_without_disclosing_its_path(regional, monkeypatch):
    from constellation_insights.cli import legacy as cli
    from constellation_insights.ui import plots

    monkeypatch.setattr(cli, "DashboardCache", object)
    app = cli.build_app()
    route = next(r for r in app.routes if r.path.startswith("/imagery/"))
    assert route.path_format == "/imagery/{z}/{x}/{y}"
    html = plots.earth().document(assets_url="/assets")
    assert '"url":"/imagery/{z}/{x}/{y}"' in html
    assert "City &lt;test&gt; &amp; County" in html
    assert str(regional) not in html


def test_route_reads_tms_rows_and_refuses_gaps(regional):
    (route,) = routes()

    def get(coords):
        scope = {"type": "http", "method": "GET", "path": "/imagery/" + coords}
        match, child = route.matches(scope)
        assert match == Match.FULL
        return route.endpoint(Request(scope | child))

    response = get("8/53/97")
    assert response.body == b"\x89PNG"
    assert response.media_type == "image/png"
    assert response.headers["x-content-type-options"] == "nosniff"
    for path in ("8/53/158", "8/54/97", "7/1/1", "8/0/256", "99999/0/0"):
        assert get(path).status_code == 404


@pytest.mark.parametrize(
    "name,value",
    [
        ("format", "pbf"),
        ("bounds", "-90,0,90,91"),
        ("bounds", "nan,0,90,8"),
        ("bounds", "0,0,-1,10"),
        ("scheme", "xyz"),
        ("attribution", " "),
        ("minzoom", "20"),
        ("maxzoom", "23"),
    ],
)
def test_reject_invalid_archive_at_startup(regional, name, value):
    with closing(sqlite3.connect(regional)) as db, db:
        db.execute("INSERT INTO metadata VALUES (?,?)", (name, value))
    with pytest.raises(ValueError, match="CONSTELLATION_INSIGHTS_MBTILES"):
        routes()


def test_plain_text_credit_override(regional, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_ATTRIBUTION", "USGS & USDA")
    assert imagery.configuration(served=True)["credit"] == "USGS &amp; USDA"


def test_missing_archive_cannot_create_empty_db(monkeypatch, tmp_path):
    path = tmp_path / "missing.mbtiles"
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_MBTILES", str(path))
    with pytest.raises(ValueError, match="CONSTELLATION_INSIGHTS_MBTILES"):
        routes()
    assert not path.exists()


@pytest.fixture
def months(tmp_path, monkeypatch):
    root = tmp_path / "Blue Marble"
    root.mkdir()
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_BLUE_MARBLE", str(root))
    for month in ("08", "12"):
        with closing(sqlite3.connect(root / f"{month}.mbtiles")) as db, db:
            db.executescript("""
                CREATE TABLE metadata(name TEXT, value TEXT);
                CREATE TABLE tiles(zoom_level INTEGER, tile_column INTEGER,
                                   tile_row INTEGER, tile_data BLOB);
                INSERT INTO metadata VALUES
                    ('bounds','-180,-85.05112878,180,85.05112878'), ('format','jpg'),
                    ('minzoom','0'), ('maxzoom','8'), ('scheme','tms');
            """)
            db.execute(
                "INSERT INTO metadata VALUES('attribution', ?)", (f"NASA & {month}",)
            )
            db.execute("INSERT INTO tiles VALUES(1,0,1,?)", (month.encode(),))
    return root


def test_blue_marble_lists_available_months_without_revealing_paths(
    months, monkeypatch
):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_ATTRIBUTION", "Local photo credit")
    assert imagery.blue_marble(served=True) == {
        str(int(month)): {
            "url": f"/blue-marble/{month}/{{z}}/{{x}}/{{y}}",
            "credit": f"NASA &amp; {month}",
            "minZoom": 0,
            "maxZoom": 8,
        }
        for month in ("08", "12")
    }
    assert imagery.blue_marble(served=False) is None
    assert imagery.configuration(served=False) == {"url": None}
    assert imagery.configuration(served=True) is None
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_IMAGERY", "offline")
    assert imagery.configuration(served=True) == {"url": None}
    assert imagery.blue_marble(served=True)["8"]["maxZoom"] == 8


def test_monthly_layers_reach_both_geographic_views_and_stay_out_of_exports(months):
    from constellation_insights.ui import plots

    for figure in (plots.earth(), plots.sun_earth()):
        page = figure.document(assets_url="/assets")
        assert "const blueMarble=" in page
        assert str(months) not in page
        for month in ("08", "12"):
            assert f"/blue-marble/{month}/" in page
    standalone = plots.earth().document()
    assert "const blueMarble=null;" in standalone
    assert "/blue-marble/08/" not in standalone
    assert "const blueMarble=" not in plots.sun().document(assets_url="/assets")


def test_composed_atlas_keeps_geography_and_serves_tiles_before_marimo(
    months, regional, monkeypatch
):
    from test_page_composition import ROOT, request

    import constellation_insights as ci
    from constellation_insights.server import atlas

    # Do not reuse or cache a document built with another test's imagery settings.
    monkeypatch.setattr(atlas, "_document", atlas._document.__wrapped__)
    app = ci.app(ROOT / "constellation-insights.toml")
    status, page = request(app, "/p/lightning/")
    assert status == 200
    assert "/assets/places.json?v=" in page
    assert "/assets/geography.js?v=" in page
    assert "/assets/notebooks.js?v=" in page
    assert "/assets/time-picker.js?v=" in page
    assert "/imagery/{z}/{x}/{y}" in page
    assert "/blue-marble/08/{z}/{x}/{y}" in page
    assert request(app, "/blue-marble/08/1/0/0") == (200, "08")
    assert request(app, "/imagery/8/53/97", binary=True) == (200, b"\x89PNG")


def test_month_routes_match_only_configured_files_and_keep_regional_tiles(
    months, regional, monkeypatch
):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_IMAGERY", "hybrid")
    (months / "13.mbtiles").touch()
    (months / "backup.mbtiles").touch()
    registered = routes()
    assert len(registered) == 3
    assert imagery.configuration(served=True)["online"] is True

    def get(path):
        scope = {"type": "http", "method": "GET", "path": path}
        for route in registered:
            match, child = route.matches(scope)
            if match == Match.FULL:
                return route.endpoint(Request(scope | child))
        return None

    assert get("/imagery/8/53/97").body == b"\x89PNG"
    for month in ("08", "12"):
        response = get(f"/blue-marble/{month}/1/0/0")
        assert response.body == month.encode()
        assert response.media_type == "image/jpeg"
        assert get(f"/blue-marble/{month}/1/0/1").status_code == 404
    for name in ("01", "8", "13", "backup", "../Denver"):
        assert get(f"/blue-marble/{name}/1/0/0") is None


def test_missing_or_invalid_months_fail_at_startup(tmp_path, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_BLUE_MARBLE", str(tmp_path))
    with pytest.raises(ValueError, match="CONSTELLATION_INSIGHTS_BLUE_MARBLE"):
        routes()
    (tmp_path / "08.mbtiles").touch()
    with pytest.raises(ValueError, match="08.mbtiles"):
        routes()


def test_monthly_layer_cannot_follow_links_outside_its_directory(months, regional):
    (months / "03.mbtiles").symlink_to(regional)
    with pytest.raises(ValueError, match="03.mbtiles"):
        routes()
