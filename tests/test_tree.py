from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from constellation_insights.config.declare import load
from constellation_insights.science.tree import build, resolve
from constellation_insights.storage.contract import build as stamp
from constellation_insights.storage.lake import Lake, write

ROOT = Path(__file__).parents[1]
NOW = datetime(2026, 12, 17, 4, tzinfo=UTC)

SOURCE = """
title = "{id}"
agency = "NOAA"
access = "open"
license = "open"
url = "https://example.org/"
hosts = ["example.org"]
every = "10m"
timeout = "60s"
max_mb_per_run = 1
max_mb_per_day = 1
"""
DATASET = """
[[request]]
format = "csv"
dataset = "{id}"
urls = ["https://example.org/{id}.csv"]
[[dataset]]
id = "{id}"
title = "{id}"
frame = "space"
key = ["platform", "time"]
primary = "time"
keep = "forever"
sampling = {{ design = "complete" }}
{extra}
columns = {{ time = {{}}, platform = {{}} }}
"""
PAGE = """
title = "{title}"
icon = "zap"
accent = "#ffffff"
order = {order}
summary = "A page."
window = "7d"
caveats = []
metric = []
panel = []
[reads]
{reads}
[context]
{context}
"""


def source(root, id, **datasets):
    folder = root / "sources" / id
    folder.mkdir(parents=True)
    tables = [DATASET.format(id=d, extra=extra) for d, extra in datasets.items()]
    (folder / "source.toml").write_text(SOURCE.format(id=id) + "".join(tables))


def page(root, id, reads, context="", order=10):
    folder = root / "phenomena" / id
    folder.mkdir(parents=True)
    text = PAGE.format(title=id.title(), reads=reads, context=context, order=order)
    (folder / "phenomenon.toml").write_text(text)


@pytest.fixture
def root(tmp_path):
    (tmp_path / "constellations").symlink_to(ROOT / "constellations")
    source(tmp_path, "noaa_glm", flashes='cadence = "1h"', weekly_sample="")
    source(tmp_path, "usgs_quakes", events="")
    source(
        tmp_path,
        "celestrak_gp",
        ephemeris='health = "modelled"',
        status='health = "operator"',
    )
    orbits = 'orbits = "celestrak_gp/ephemeris"'
    flashes = 'flashes = ["noaa_glm/flashes", "noaa_glm/weekly_sample"]'
    page(tmp_path, "lightning", flashes, orbits, order=20)
    page(tmp_path, "earthquake", 'events = "usgs_quakes/events"', orbits)
    return tmp_path


class Rows:
    """Stands in for the lake: {dataset: {platform: hours since its newest row}}."""

    def __init__(self, **datasets):
        self.datasets = {k.replace("__", "/"): v for k, v in datasets.items()}

    def info(self, id):
        if id in self.datasets:
            ages = self.datasets[id].items()
            return SimpleNamespace(
                platforms={
                    name: {"rows": 1, "last": NOW - timedelta(hours=age)}
                    for name, age in ages
                }
            )


def tree(root, lake):
    decls, errors = load(root)
    assert errors == []
    return build(decls, lake, now=NOW)


def parents(tree, key):
    return {node["title"] for node in tree["nodes"] if key in node["children"]}


def test_a_page_appears_under_every_platform_its_rows_came_from(root):
    result = tree(
        root,
        Rows(
            noaa_glm__flashes={"GOES-18": 0.5, "GOES-19": 0.1},
            usgs_quakes__events={"USGS seismic network": 1},
            celestrak_gp__ephemeris={"NOAA-20": 0},
        ),
    )
    assert parents(result, "p/lightning") == {"GOES-18", "GOES-19"}
    assert parents(result, "d/noaa_glm/flashes") == {"GOES-18", "GOES-19"}
    assert parents(result, "p/earthquake") == {"USGS seismic network"}
    assert parents(result, "s/usgs-seismic") == {"Ground networks"}
    lightning = resolve(result, "phenomenon", "lightning")
    assert lightning["why"] == ["noaa_glm/flashes"]
    assert (lightning["state"], lightning["age_s"]) == ("ok", 360)
    assert resolve(result, "satellite", "60133")["children"] == [
        "s/60133/health",
        "d/noaa_glm/flashes",
        "p/lightning",
    ]


def test_the_link_follows_the_data_without_a_file_change(root):
    before = tree(root, Rows(noaa_glm__flashes={"GOES-18": 0}))
    after = tree(root, Rows(noaa_glm__flashes={"GOES-19": 0}))
    assert parents(before, "p/lightning") == {"GOES-18"}
    assert parents(after, "p/lightning") == {"GOES-19"}


def test_the_first_fallback_with_rows_places_the_page(root):
    result = tree(root, Rows(noaa_glm__weekly_sample={"GOES-19": 30}))
    assert resolve(result, "phenomenon", "lightning")["why"] == [
        "noaa_glm/weekly_sample"
    ]


def test_only_enabled_platforms_appear_and_old_rows_do_not_bring_one_back(root):
    result = tree(root, Rows(noaa_glm__flashes={"Himawari-9": 0}))
    titles = {node["title"] for node in result["nodes"]}
    assert titles.isdisjoint({"Himawari-9", "Meteosat-12", "Sentinel-3A"})
    assert result["roots"] == [
        *("c/goes-r", "c/jpss", "c/eos", "c/landsat", "c/gpm", "c/sdo"),
        *("c/l1", "c/ground"),
    ]
    # Its page can still be opened, but no platform leads to it.
    assert parents(result, "p/lightning") == set()
    assert resolve(result, "phenomenon", "lightning")["state"] == "empty"


def test_l1_craft_are_listed_without_an_orbit(root):
    result = tree(root, Rows())
    solar = resolve(result, "platform", "solar-1")
    assert (solar["title"], solar["kind"], solar["state"]) == (
        *("SOLAR-1", "platform"),
        "empty",
    )
    assert parents(result, "s/solar-1") == {"L1 craft"}
    assert resolve(result, "health", "solar-1")["href"] == "/s/solar-1/health/"
    assert resolve(result, "health", "airports") is None


def test_a_silent_satellite_is_stale_even_with_a_fresh_orbit(root):
    result = tree(
        root,
        Rows(
            noaa_glm__flashes={"GOES-19": 3, "GOES-18": 0},
            celestrak_gp__ephemeris={"GOES-19": -24, "SDO": -24},
            celestrak_gp__status={"GOES-19": 0},
        ),
    )
    goes = resolve(result, "satellite", "60133")
    assert (goes["state"], goes["age_s"]) == ("stale", 3 * 3600)
    assert resolve(result, "constellation", "goes-r")["state"] == "ok"
    # An orbit says where SDO is, not that anything has been received from it.
    assert resolve(result, "satellite", "36395")["state"] == "empty"
    assert resolve(result, "dataset", "celestrak_gp/ephemeris")["age_s"] == 0


def test_products_and_notebooks_follow_what_they_read(root):
    folder = root / "algorithms/bursts"
    folder.mkdir(parents=True)
    (folder / "algorithm.toml").write_text(
        'name = "Bursts"\nversion = "1.0.0"\ndescription = "x"\nkind = "events"\n'
        'inputs = { flashes = "noaa_glm/flashes" }\n'
        'rule = { column = "time", op = ">", value = 0 }\n'
    )
    page(root, "bursts", 'bursts = "derived/bursts"')
    (root / "phenomena/lightning/notebook.py").write_text("")
    (root / "notebooks").mkdir()
    (root / "notebooks/quality.py").write_text(
        '# /// script\n# [tool.orbital]\n# title = "Quality"\n# summary = "x"\n'
        '# reads = ["noaa_glm/flashes"]\n# ///\n'
    )
    result = tree(
        root,
        Rows(noaa_glm__flashes={"GOES-19": 0}, derived__bursts={"GOES-19": 5}),
    )
    product = resolve(result, "product", "derived/bursts")
    assert (product["href"], product["why"]) == (
        "/d/derived/bursts/",
        ["noaa_glm/flashes"],
    )
    for key in ("d/derived/bursts", "p/bursts", "n/quality"):
        assert parents(result, key) == {"GOES-19"}
    assert parents(result, "n/lightning") == {"Lightning"}


def test_every_child_and_root_is_a_node(root):
    result = tree(root, Rows(noaa_glm__flashes={"GOES-18": 0}))
    keys = [node["key"] for node in result["nodes"]]
    assert len(keys) == len(set(keys))
    used = [key for node in result["nodes"] for key in node["children"]]
    assert {*used, *result["roots"]} <= set(keys)


def test_rows_written_to_a_lake_place_the_page(root, tmp_path, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_LAKE", str(tmp_path / "lake"))
    datasets = load(root)[0].sources["noaa_glm"].datasets
    columns = {
        "time": ["2026-12-17T03:00:00Z", "2026-12-17T03:30:00Z"],
        "platform": ["GOES-18", "GOES-19"],
    }
    stored, rejects = stamp(datasets["flashes"], columns)
    assert rejects == []
    write("noaa_glm", {"flashes": stored}, datasets, meta={})
    result = tree(root, Lake())
    assert parents(result, "p/lightning") == {"GOES-18", "GOES-19"}
    assert resolve(result, "satellite", "60133")["age_s"] == 1800
