import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

import constellation_insights
from constellation_insights.cli import legacy as cli
from constellation_insights.config.declare import load
from constellation_insights.config.validate import refused, run

ROOT = Path(__file__).parents[1]
FIXTURES = Path(__file__).parent / "fixtures"
COLD = "phenomena/cold_spells/phenomenon.toml"
FIRMS = "sources/nasa_firms/source.toml"
GLM = "sources/noaa_glm/source.toml"

METAR = """
title = "Airport reports"
agency = "Iowa State University"
access = "open"
license = "open"
url = "https://example.org/"
hosts = ["example.org"]
every = "1h"
timeout = "60s"
max_mb_per_run = 1
max_mb_per_day = 1
"""
REPORTS = """
[[request]]
format = "csv"
dataset = "{id}"
urls = ["https://example.org/{id}.csv"]
[[dataset]]
id = "{id}"
title = "Reports"
frame = "earth"
key = ["station", "time"]
primary = "temperature"
keep = "90d"
sampling = {{ design = "complete" }}
[dataset.columns]
time = {{}}
lat = {{}}
lon = {{}}
elevation = {{}}
platform = {{ const = "METAR airports" }}
station = {{}}
temperature = {{ units = "degC" }}
"""
EPHEMERIS = """
title = "Orbits"
agency = "CelesTrak"
access = "open"
license = "open"
url = "https://celestrak.org/"
hosts = ["celestrak.org"]
every = "6h"
timeout = "60s"
max_mb_per_run = 1
max_mb_per_day = 1
adapter = "adapter.py"
[[request]]
format = "json"
urls = ["https://celestrak.org/NORAD/elements/gp.php?{query}&FORMAT=json"]
each = { query = ["GROUP=weather", "CATNR=37849"] }
"""
ORBIT = """
[[dataset]]
id = "{id}"
title = "Orbit"
frame = "earth"
key = ["platform", "time"]
primary = "elevation"
keep = "90d"
sampling = {{ design = "complete" }}
columns = {{ time = {{}}, lat = {{}}, lon = {{}}, elevation = {{}}, platform = {{}} }}
"""


# The signatures agreed in the contract, so these tests do not need the page engine.
def _panels():
    def hist(rows, *, x, bin, by=None, xscale="linear"): ...
    def events(rows, *, lane, color=None): ...
    def grid(rows, *, x, y, value=None, reduce="count"): ...
    def series(rows, *, y=None, reduce=None, every=None, by=None): ...
    def custom(data, *, call, params=None): ...
    def count(rows): ...
    def age(rows): ...
    def field(rows, *, field): ...
    def quantile(rows, *, field, q): ...

    fields = ("distinct", "min", "max", "median", "sum")
    stats = {"count": count, "age": age, "share": count, "rate": count}
    return SimpleNamespace(
        **{f.__name__: f for f in (hist, events, grid, series, custom)},
        STATS=stats | {"quantile": quantile} | dict.fromkeys(fields, field),
    )


@pytest.fixture(autouse=True)
def engine(monkeypatch):
    monkeypatch.setattr(constellation_insights, "panels", _panels(), raising=False)


@pytest.fixture
def root(tmp_path):
    root = tmp_path / "root"
    shutil.copytree(FIXTURES / "valid", root)
    metar = root / "sources/iem_metar"
    metar.mkdir()
    tables = REPORTS.format(id="reports") + REPORTS.format(id="reports_3h")
    (metar / "source.toml").write_text(METAR + tables)
    orbits = root / "sources/celestrak_gp"
    orbits.mkdir()
    tables = ORBIT.format(id="elements") + ORBIT.format(id="ephemeris")
    (orbits / "source.toml").write_text(EPHEMERIS + tables)
    shutil.copy(root / "sources/noaa_glm/adapter.py", orbits)
    # These two need the space weather source and an icon that is not bundled yet.
    shutil.rmtree(root / "algorithms/flare_xrs")
    edit(root, COLD, 'icon = "snowflake"', 'icon = "thermometer"')
    return root


def edit(root, file, old, new):
    path = root / file
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new, 1))


def problems(root):
    return [(p.file, p.key, p.problem) for p in run(root)]


def test_a_complete_tree_has_no_problems(root):
    assert problems(root) == []


def test_uninstalled_legacy_page_engine_is_reported_with_other_errors(
    root, monkeypatch
):
    monkeypatch.delattr(constellation_insights, "panels")
    edit(root, COLD, 'icon = "thermometer"', 'icon = "not-an-icon"')
    found = problems(root)
    assert any(
        file == COLD and key == "" and "panel engine that is not installed" in problem
        for file, key, problem in found
    )
    assert any(file == COLD and key == "icon" for file, key, _ in found)


def test_this_repository_has_no_problems(monkeypatch):
    if any(ROOT.glob("phenomena/*/phenomenon.toml")):
        monkeypatch.delattr(constellation_insights, "panels")
    assert [str(problem) for problem in run(ROOT)] == []


def test_one_run_lists_the_errors_of_every_file_and_between_files():
    found = problems(FIXTURES / "broken")
    single = load(FIXTURES / "broken")[1]
    assert found[: len(single)] == [(e.file, e.key, e.problem) for e in single]
    dangling = "phenomena/dangling/phenomenon.toml"
    assert {(file, key) for file, key, _ in found[len(single) :]} == {
        (dangling, "reads.rows"),
        (dangling, "icon"),
        (dangling, "panel[0].bins"),
        (dangling, "panel[0].bin"),
    }


@pytest.mark.parametrize(
    ("file", "old", "new", "key", "problem"),
    [
        # References
        (COLD, '"iem_metar/reports", ', '"iem_metar/report", ', "reads.reports", "did you mean 'iem_metar/reports"),
        (COLD, '"derived/freeze_onset"', '"derived/freeze_onse"', "reads.spells", "did you mean 'derived/freeze_onset'"),
        (GLM, "celestrak_gp/elements", "celestrak_gp/element", "context", "did you mean"),
        ("notebooks/glm_quality.py", "noaa_glm/flashes", "noaa_glm/flash", "tool.orbital.reads", "did you mean"),
        (COLD, '"thermometer"', '"thermomter"', "icon", "did you mean 'thermometer'"),
        # Columns
        (COLD, 'lane = "station"', 'lane = "statoin"', "panel[0].lane", "did you mean 'station'"),
        (COLD, 'sort = "lowest"', 'sort = "-lowets"', "list.sort", "did you mean 'lowest'"),
        (COLD, '[["temperature"', '[["temprature"', "metric[3].where", "iem_metar/reports,"),
        (COLD, 'color = "lowest"', 'color = "low"', "map.color", "is not in derived/freeze_onset"),
        (COLD, '"hours", ', '"hour", ', "record.fields", "did you mean 'hours'"),
        (COLD, 'field = "lowest"\nop', 'field = "lowst"\nop', "filter[0].field", "did you mean 'lowest'"),
        ("algorithms/freeze_onset/algorithm.toml", 'by = "station"', 'by = "site"', "rule.by", "is not in iem_metar/reports"),
        # Arguments
        (COLD, "bin = 2", "bins = 2", "panel[1].bins", "is not an argument of hist, did you mean 'bin'?"),
        (COLD, "bin = 2", "", "panel[1].bin", "is required by hist"),
        (COLD, 'stat = "distinct"\nfield = "station"', 'stat = "distinct"', "metric[1].field", "is required"),
        (COLD, 'stat = "min"', 'stat = "quantile"', "metric[2].q", "is required by quantile"),
        (COLD, 'kind = "events"\n', 'kind = "custom"\ncall = "panels.py:draw"\n', "panel[0].call", "beside this file"),
        # Where data may come from
        (FIRMS, 'hosts = [', 'hosts = ["data.lpdaac.earthdatacloud.nasa.gov", ', "hosts", "needs a login"),
        (GLM, 'bucket = "noaa-goes19"', 'bucket = "usgs-landsat"', "request[0].bucket", "is paid"),
        (GLM, 'bucket = "noaa-goes19"', 'bucket = "noaa-goes18"', "hosts", "add noaa-goes18.s3.amazonaws.com"),
        ("sources/celestrak_gp/source.toml", ', "CATNR=37849"', "", "request[0].urls", "add CATNR=37849 for Suomi NPP"),
        ("sources/celestrak_gp/source.toml", '"CATNR=37849"', '"CATNR=37849", "CATNR=99999"', "request[0].urls", "CATNR=99999 is not a declared satellite"),
    ],
)  # fmt: skip
def test_problems_name_the_file_the_key_and_the_fix(root, file, old, new, key, problem):
    edit(root, file, old, new)
    found = problems(root)
    assert any(f == file and k == key and problem in p for f, k, p in found), found


def test_open_services_on_login_domains_are_allowed(root):
    edit(root, FIRMS, "hosts = [", 'hosts = ["cmr.earthdata.nasa.gov", ')
    assert problems(root) == []


def test_a_bucket_named_in_the_path_is_checked_too(root):
    file = "sources/iem_metar/source.toml"
    edit(root, file, 'hosts = ["', 'hosts = ["s3.amazonaws.com", "')
    edit(root, file, "example.org/reports.csv", "s3.amazonaws.com/sentinel-s1-l1c/x")
    assert [(f, k) for f, k, _ in problems(root)] == [(file, "request[0].urls")]


@pytest.mark.parametrize(
    "line",
    [
        "import socket",
        "from urllib.request import urlopen",
        "    import boto3",
        "from http import client",
    ],
)
def test_an_adapter_cannot_open_a_connection(root, line):
    path = root / "sources/noaa_glm/adapter.py"
    path.write_text(
        f"import json\ndef decode(path, meta):\n    pass\nif 1:\n    {line.strip()}\n"
    )
    ((file, key, problem),) = problems(root)
    assert (file, key) == ("sources/noaa_glm/adapter.py", "line 5")
    assert "cannot import" in problem and "follow()" in problem


def test_an_adapter_needs_decode_and_valid_python(root):
    path = root / "sources/noaa_glm/adapter.py"
    path.write_text("def decod(path, meta):\n    pass\n")
    assert "decode(path, meta)" in problems(root)[0][2]
    path.write_text("def decode(:\n")
    assert problems(root)[0][1] == "line 1"


def product(root, id, text):
    folder = root / "algorithms" / id
    folder.mkdir()
    (folder / "algorithm.toml").write_text(
        f'name = "{id}"\nversion = "1.0.0"\ndescription = "x"\n{text}'
    )
    return f"algorithms/{id}/algorithm.toml"


def test_products_that_read_each_other_are_reported_once_per_loop(root):
    rule = 'rule = { column = "time", op = ">", value = 0 }\n'
    for id, other in (("a", "b"), ("b", "a"), ("c", "c")):
        product(root, id, f'kind = "events"\ninputs.x = "derived/{other}"\n{rule}')
    loops = [p for _, key, p in problems(root) if key == "inputs"]
    assert len(loops) == 2
    assert "depends on itself: c -> c" in loops


def test_a_fusion_is_checked_against_both_sides(root):
    file = product(
        root,
        "strikes",
        'kind = "fusion"\n'
        'inputs = { left = "noaa_glm/flashes", right = "iem_metar/reports" }\n'
        'match = { time = "30m", take = ["wind"], pick = "max:gust" }\n',
    )
    found = {key: p for f, key, p in problems(root) if f == file}
    assert found.keys() == {"match.km", "match.take", "match.pick"}
    edit(
        root, file, 'take = ["wind"], pick = "max:gust"', 'km = 50, take = ["station"]'
    )
    assert problems(root) == []
    edit(root, COLD, 'spells = "derived/freeze_onset"', 'spells = "derived/strikes"')
    edit(root, COLD, 'lane = "station"', 'lane = "right_station"')
    keys = {key for _, key, _ in problems(root)}
    assert "panel[0].lane" not in keys and "panel[1].x" in keys


def test_a_broken_source_is_not_reported_again_by_its_readers(root):
    edit(root, "sources/iem_metar/source.toml", 'every = "1h"', 'every = "hourly"')
    assert [key for _, key, _ in problems(root)] == ["every"]


def lightning(root, stat, context=""):
    text = (root / COLD).read_text()
    head, _ = text.split("[reads]")
    metric = '[[metric]]\nlabel = "x"\nstat = "{}"\n'
    folder = root / "phenomena/lightning"
    folder.mkdir()
    (folder / "phenomenon.toml").write_text(
        f'{head}[reads]\nflashes = "noaa_glm/flashes"\n[context]\n{context}\n'
        + metric.format(stat)
        + metric.format("age") * 3
        + '[[panel]]\nid = "map"\nkind = "grid"\ntitle = "x"\nx = "lon"\ny = "lat"\n'
        'value = "energy"\nreduce = "max"\n'
    )


def test_a_rate_needs_the_ledger_of_what_was_observed(root):
    lightning(root, "rate")
    ((_, key, problem),) = problems(root)
    assert key == "metric[0].stat" and "Add noaa_glm/granules to [context]" in problem
    shutil.rmtree(root / "phenomena/lightning")
    lightning(root, "rate", 'granules = "noaa_glm/granules"')
    assert problems(root) == []


def test_a_map_of_counts_needs_complete_sampling(root):
    lightning(root, "age")
    edit(root, "phenomena/lightning/phenomenon.toml", 'reduce = "max"', "")
    ((_, key, problem),) = problems(root)
    assert key == "panel[0].reduce" and "only part of the time" in problem


@pytest.mark.parametrize(
    ("design", "allowed", "denied"),
    [
        ("complete", {"count", "rate", "sum", "fit"}, set()),
        ("capped", {"fit"}, {"count", "rate", "sum"}),
        ("block_max", {"count", "rate"}, {"sum", "fit"}),
        ("detections_only", {"count", "sum", "fit"}, {"rate"}),
        ("windows", {"sum", "fit"}, {"count", "rate"}),
    ],
)
def test_the_sampling_design_decides_what_can_be_computed(design, allowed, denied):
    sampling = {"design": design}
    assert not any(refused(sampling, name) for name in allowed)
    assert all(refused(sampling, name) for name in denied)


def test_a_notebook_lists_what_it_reads(root):
    path = root / "notebooks/glm_quality.py"
    path.write_text(path.read_text() + 'lake.read("noaa_glm/granules")\n')
    ((_, key, problem),) = problems(root)
    assert key == "tool.orbital.reads" and "add 'noaa_glm/granules'" in problem


def test_a_notebook_address_is_used_once(root):
    shutil.copy(root / "notebooks/glm_quality.py", root / "notebooks/cold_spells.py")
    assert problems(root) == []
    (root / "phenomena/cold_spells/notebook.py").write_text("")
    assert "/n/cold_spells/ is already" in problems(root)[0][2]


def test_nothing_a_page_loads_comes_from_a_cdn(root):
    path = root / "src/constellation_insights/assets/page.js"
    path.parent.mkdir(parents=True)
    path.write_text(
        "// ok https://example.org\nload('https://cdn.jsdelivr.net/x.js')\n"
    )
    ((file, key, _),) = problems(root)
    assert (file, key) == ("src/constellation_insights/assets/page.js", "line 2")


def test_the_command_checks_the_whole_tree(monkeypatch, capsys):
    monkeypatch.setattr(cli, "ROOT", FIXTURES / "broken")
    monkeypatch.setattr("sys.argv", ["constellation-insights", "validate"])
    with pytest.raises(SystemExit) as stopped:
        cli.main()
    assert stopped.value.code == 1
    assert "sources/demo_feed/source.toml" in capsys.readouterr().err
