import shutil
from datetime import timedelta
from pathlib import Path

import pytest

from dataviz.contract import build
from dataviz.declare import duration, load

FIXTURES = Path(__file__).parent / "fixtures"
SOURCE = "sources/nasa_firms/source.toml"


@pytest.fixture
def root(tmp_path):
    shutil.copytree(FIXTURES / "valid", tmp_path / "root")
    return tmp_path / "root"


def edit(root, file, *changes):
    path = root / file
    text = path.read_text()
    for old, new in changes:
        assert old in text
        text = text.replace(old, new, 1)
    path.write_text(text)
    return [(error.key, error.problem) for error in load(root)[1]]


def test_every_kind_of_declaration_loads():
    decls, errors = load(FIXTURES / "valid")
    assert errors == []
    assert decls.platforms["43013"].model == {"deck": "boom", "panels": 4}
    assert decls.platforms["37849"].feed == "CATNR=37849"
    solar = decls.platforms["solar-1"]
    assert (solar.location, solar.feed, solar.group) == ("l1", None, "demo")
    source = decls.sources["nasa_firms"]
    assert source.every == timedelta(hours=3)
    detections = decls.datasets["nasa_firms/detections"]
    assert detections.keep == timedelta(days=90)
    assert detections.where == (("confidence", "!=", "l"),)
    assert detections.columns["time"].from_ == ("acq_date", "acq_time")
    assert detections.attribution == "NASA LANCE"
    assert detections.platforms == decls.platform_names
    assert decls.platform_names["GOES East"] == "GOES-19"
    assert decls.datasets["nasa_firms/detections_thinned"].keep is None
    product = decls.products["freeze_onset"]
    assert product.inputs == {"reports": ("iem_metar/reports", "iem_metar/reports_3h")}
    page = decls.phenomena["cold_spells"]
    assert list(page.reads) == ["spells", "reports"]
    assert [panel["kind"] for panel in page.panels] == ["events", "hist"]
    assert list(decls.notebooks) == ["glm_quality"]
    assert decls.notebooks["glm_quality"].context == ("celestrak_gp/ephemeris",)


def test_a_declared_dataset_turns_feed_rows_into_stored_ones():
    decls, _ = load(FIXTURES / "valid")
    stored, rejects = build(
        decls.datasets["nasa_firms/detections"],
        {
            "time": ["2026-12-160005", "2026-12-160006", "2026-12-160007"],
            "lat": ["1.5", "2", "3"],
            "lon": ["10", "20", "30"],
            "platform": ["N20", "A", "H9"],
            "frp": ["12.5", "3", "4"],
        },
    )
    assert stored["platform"].tolist() == ["NOAA-20", "Aqua"]
    assert stored["instrument"].tolist() == ["VIIRS", "MODIS"]
    assert stored["frp"].tolist() == [12.5, 3]
    assert [reject.example for reject in rejects] == ["H9"]


def test_a_ledger_has_the_standard_columns():
    decls, _ = load(FIXTURES / "valid")
    for name in ("delivery", "granules"):
        columns = decls.datasets[f"noaa_glm/{name}"].columns
        assert {"object", "bytes", "latency_s", "received"} <= columns.keys()


def test_absent_folders_declare_nothing(tmp_path):
    decls, errors = load(tmp_path)
    assert errors == []
    assert not (decls.platforms or decls.sources or decls.products or decls.phenomena)


def test_the_repository_loads_without_errors():
    decls, errors = load(Path(__file__).parents[1])
    assert [str(error) for error in errors] == []
    assert {"60133", "43013"} <= decls.platforms.keys()
    assert "41836" not in decls.platforms


def test_one_run_reports_every_planted_error():
    decls, errors = load(FIXTURES / "broken")
    found = {}
    for error in errors:
        found.setdefault(error.file.split("/")[0], set()).add(error.key)
    feed = "dataset.detections"
    assert found == {
        "constellations": {
            "colour",
            "satellites.60133.instruments",
            "satellites.60133.model.panels",
            "satellites.51850",
            "satellites.51850.feed",
            "platforms.solar-1.feed",
            "platforms.solar-1.location",
        },
        "sources": {
            "access",
            "credentials",
            "every",
            "request[0].dataset",
            "request[0].urls",
            feed,
            f"{feed}.cadance",
            f"{feed}.key",
            f"{feed}.sampling.ledger",
            f"{feed}.columns.lat",
            f"{feed}.columns.frp.units",
            f"{feed}.columns.platform.map",
        },
        "algorithms": {"version", "kind", "inputs"},
        "phenomena": {
            "accent",
            "metric",
            "metric[0].stat",
            "panel[0].kind",
            "panel[0].data",
            "panel[0].where",
        },
        "notebooks": {
            "tool.orbital.read",
            "tool.orbital.reads",
            "tool.orbital.summary",
        },
    }
    assert list(decls.phenomena) == ["dangling"]
    assert not (decls.platforms or decls.sources or decls.products or decls.notebooks)


def test_three_mistakes_in_one_file_are_three_errors(root):
    errors = edit(
        root,
        SOURCE,
        ('every = "3h"', 'every = "soon"'),
        ('cadence = "12h"', 'cadense = "12h"'),
        ('primary = "frp"', 'primary = "fpr"'),
    )
    assert sorted(errors) == [
        ("dataset.detections.cadense", "unknown key, did you mean 'cadence'?"),
        ("dataset.detections.primary", "'fpr': did you mean 'frp'?"),
        ("every", '\'soon\' is not a duration such as "5m", "3h" or "7d"'),
    ]


@pytest.mark.parametrize(
    ("old", "new", "key", "problem"),
    [
        ('access = "open"', 'access = "login"', "access", 'must be "open"'),
        ('access = "open"', 'access = "open"\ncredentials = "x"', "credentials", "not allowed"),
        ('frame = "earth"', 'frame = "sun"', "dataset.detections.columns.lat", "cannot hold lat"),
        ('units = "MW", name', 'type = "float64", name', "dataset.detections.columns.frp.units", "required for a number"),
        ("hosts = [", 'hosts = ["example.org"]\ncontext = [] #', "request[0].urls", "not listed in hosts"),
        ('cadence = "12h"', 'unlisted = "drop"', "dataset.detections.unlisted", "remove"),
        ('N = "Suomi NPP"', 'N = "Suomi NP"', "dataset.detections.columns.platform.map", "did you mean 'Suomi NPP'"),
        ('from = "latitude"', 'from = "latitude", units = "m"', "dataset.detections.columns.lat.units", "degrees_north"),
        ('dataset = "detections"\n', "", "request[0].dataset", "is required"),
    ],
)  # fmt: skip
def test_source_rules_name_the_key_and_the_fix(root, old, new, key, problem):
    errors = edit(root, SOURCE, (old, new))
    assert any(k == key and problem in text for k, text in errors), errors


def test_an_unknown_platform_is_reported_but_the_source_still_loads(root):
    edit(root, SOURCE, ('N = "Suomi NPP"', 'N = "NOAA-99"'))
    decls, errors = load(root)
    assert len(errors) == 1 and "nasa_firms" in decls.sources


def test_a_file_that_is_not_toml_does_not_hide_the_others(root):
    (root / SOURCE).write_text("title = ")
    (root / "phenomena/cold_spells/phenomenon.toml").write_text("title = 'Cold'")
    decls, errors = load(root)
    assert {error.file for error in errors} == {
        SOURCE,
        "phenomena/cold_spells/phenomenon.toml",
    }
    assert list(decls.sources) == ["noaa_glm"]


def test_rows_are_only_removed_after_reading_the_whole_feed(root):
    remove = 'cadence = "12h"', 'unlisted = "remove"'
    assert edit(root, SOURCE, remove) == []
    other = 'urls = ["https://firms.modaps.eosdis.nasa.gov/other.csv", '
    (error,) = edit(root, SOURCE, ("urls = [", other))
    assert error[0] == "dataset.detections.unlisted"
    assert "needs the whole feed at one address" in error[1]


def test_a_source_may_name_a_platform_that_is_switched_off(root):
    assert edit(root, SOURCE, ('N = "Suomi NPP"', 'N = "Himawari-9"')) == []


def test_enabling_a_group_brings_its_platforms_back(root):
    path = root / "constellations/elsewhere/constellation.toml"
    assert "41836" not in load(root)[0].platforms
    path.write_text(path.read_text().replace("enabled = false", "enabled = true"))
    assert "41836" in load(root)[0].platforms


def test_a_name_belongs_to_one_platform_even_when_switched_off(root):
    path = root / "constellations/elsewhere/constellation.toml"
    path.write_text(path.read_text().replace("Himawari-9", "noaa-20"))
    (error,) = load(root)[1]
    assert error.key == "satellites.41836" and "already used" in error.problem


def test_manifests_of_the_old_products_are_left_to_them(root):
    path = root / "algorithms/freeze_onset/algorithm.toml"
    path.write_text('id = "x"\npages = ["weather"]\n')
    decls, errors = load(root)
    assert errors == [] and list(decls.products) == ["flare_xrs"]


def test_durations():
    assert duration("90s") == timedelta(seconds=90)
    for wrong in ("5", "5 m", "0h", "1w", 5):
        with pytest.raises(ValueError, match="is not a duration"):
            duration(wrong)
