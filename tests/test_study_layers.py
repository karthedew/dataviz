"""A study can read its own data and draw it on the Overview."""

import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

import pandas as pd
import pytest

from constellation_data import overview, plots
from constellation_insights.config.application import load_app
from constellation_insights.config.catalog import PAGES, load_phenomenologies
from constellation_insights.config.declare import OWN_DATA, load_products

ROOT = Path(__file__).resolve().parents[1]
STUDY = """title = "Aurora"
category = "Atmosphere"
description = "Auroral power."
icon = "zap"
color = "#61dfb6"
sources = ["data.py"]

[products.power]
title = "Auroral power"
source = "data.py"
geometry = "points"
"""


@pytest.fixture
def aurora(tmp_path, monkeypatch):
    (tmp_path / "phenomenologies").mkdir()
    (tmp_path / "phenomenologies/aurora.toml").write_text(STUDY)
    folder = tmp_path / "notebooks/phenomenologies/aurora"
    folder.mkdir(parents=True)
    (folder / "data.py").write_text("")
    module = ModuleType("notebooks.phenomenologies.aurora.data")
    monkeypatch.setitem(sys.modules, module.__name__, module)
    products, errors = load_products(tmp_path)
    assert errors == []
    app = load_app(ROOT / "constellation-insights.toml")
    layers = (replace(app.layers[0], product=products["aurora.power"]), app.layers[1])
    return tmp_path, module, layers


def test_a_study_with_its_own_data_stays_out_of_the_publication(aurora):
    root, _, _ = aurora
    studies = load_phenomenologies(root / "phenomenologies")
    assert studies["aurora"].sources == (OWN_DATA,)
    assert not any(study.sources == (OWN_DATA,) for study in PAGES.values())


def test_a_product_needs_the_file_that_reads_it(aurora):
    root, _, _ = aurora
    (root / "notebooks/phenomenologies/aurora/data.py").unlink()
    (error,) = load_products(root)[1]
    assert "needs notebooks/phenomenologies/aurora/data.py" in str(error)


def draw(layers):
    model = plots.overview(overview._sample(), layers=layers).model
    return {layer["key"]: layer for layer in model["replay"]["layers"]}


def test_the_globe_draws_what_the_study_returns(aurora):
    _, module, layers = aurora
    asked = []

    def layer(name, start, end):
        asked.append((name, start, end))
        rows = pd.DataFrame(
            {
                "time": [end, datetime(2026, 12, 15, 8, tzinfo=UTC), start, start],
                "lat": [1.0, 65.0, 66.0, None],
                "lon": [1.0, 20.0, 21.0, 22.0],
                "value": [0.0, 4.5, 3.0, 9.0],
                "label": ["at the end", "later", "first", "no position"],
            }
        )
        rows.attrs = {"unit": "GW", "agency": "Example"}
        return rows

    module.layer = layer
    drawn = draw(layers)["aurora.power"]
    ((name, start, end),) = asked
    assert name == "power" and start.tzinfo and start < end
    assert [row["label"] for row in drawn["rows"]] == ["first", "later"]
    assert drawn["rows"][1]["time"] == 1_797_321_600_000
    assert drawn["source"]["unit"] == "GW" and drawn["available"]


@pytest.mark.parametrize("failure", ["raises", "columns"])
def test_an_unreadable_source_leaves_the_other_layers(aurora, failure, caplog):
    _, module, layers = aurora

    def layer(name, start, end):
        if failure == "raises":
            raise OSError("the share is not mounted")
        return pd.DataFrame({"time": []})

    module.layer = layer
    drawn = draw(layers)
    assert drawn["aurora.power"]["rows"] == []
    assert not drawn["aurora.power"]["available"]
    assert "could not be read" in drawn["aurora.power"]["source"]["description"]
    assert "aurora.power not read" in caplog.text
    assert drawn[layers[1].product.id]["key"]


def test_only_a_study_that_reads_itself_is_read_again(aurora, monkeypatch):
    _, _, layers = aurora
    monkeypatch.setattr(overview, "monotonic", lambda: 1000.0)
    assert overview._fresh(layers) == 3
    assert overview._fresh(layers[1:]) == overview._fresh(None) == 0
