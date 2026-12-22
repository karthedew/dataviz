"""Phenomenologies name their products. The application chooses what Overview draws."""

import shutil
from pathlib import Path

import pytest

from constellation_insights.config.application import load_app
from constellation_insights.config.catalog import PAGES, load_phenomenologies
from constellation_insights.config.declare import load_products
from constellation_insights.config.validate import run

ROOT = Path(__file__).resolve().parents[1]
LIGHTNING = "phenomenologies/lightning.toml"
SOURCES = (
    'sources = ["observations/lightning", "storms", "observations/lightning_rate"]'
)


@pytest.fixture
def root(tmp_path):
    for name in ("phenomenologies", "algorithms"):
        shutil.copytree(ROOT / name, tmp_path / name)
    (tmp_path / "power.py").touch()
    return tmp_path


def load(root, atlas, shell="atlas"):
    config = root / "app.toml"
    config.write_text(
        f'[app]\ntitle = "A"\nshell = "{shell}"\n'
        '[[app.pages]]\nid = "power"\ntitle = "Power"\nnotebook = "power.py"\n'
        f"[app.atlas]\n{atlas}\n"
    )
    return load_app(config)


def layer(product, visible="true"):
    return f'{{ product = "{product}", visible = {visible} }}'


def problems(root, *layers):
    with pytest.raises(ValueError) as error:
        load(root, f"layers = [{', '.join(layers)}]")
    return str(error.value).splitlines()


def edit(root, old, new):
    text = (root / LIGHTNING).read_text()
    assert old in text
    (root / LIGHTNING).write_text(text.replace(old, new, 1))


def test_the_repository_declares_these_products():
    products, errors = load_products(ROOT)
    assert errors == []
    assert {p.id: (p.source, p.geometry, p.complete) for p in products.values()} == {
        "lightning.flashes": ("observations/lightning", "points", False),
        "lightning.storm_cells": ("derived/storm_detection@1.0.0", "outlines", False),
        "lightning.flash_energy": ("derived/lightning_energy@1.0.0", "none", False),
        "fire.detections": ("observations/fire", "points", False),
        "weather.temperatures": ("observations/weather", "points", False),
        "earthquake.epicenters": ("observations/earthquake", "points", True),
        "volcanology.notices": ("volcanology/reports", "points", True),
        "space_weather.xray_flux": ("observations/space_weather", "none", False),
    }
    storms = products["lightning.storm_cells"]
    assert (storms.symbol, products["lightning.flashes"].symbol) == ("ring", "bolt")
    study = PAGES["lightning"]
    assert (storms.color, storms.icon, storms.mode) == (
        study.color,
        study.icon,
        study.mode,
    )


def test_the_weekly_catalog_ignores_products(root):
    before = load_phenomenologies(root / "phenomenologies")
    assert before == PAGES
    edit(root, 'title = "Storm cells"', 'title = "Cells"')
    assert load_phenomenologies(root / "phenomenologies") == before


def test_layers_keep_the_app_order_and_initial_visibility(root):
    app = load(
        root,
        f"layers = [{layer('fire.detections')}, "
        f"{layer('lightning.storm_cells', 'false')}]",
    )
    assert [(item.product.id, item.visible) for item in app.layers] == [
        ("fire.detections", True),
        ("lightning.storm_cells", False),
    ]


def test_omitted_and_empty_layers_are_different(root):
    assert load(root, "").layers is None
    assert load(root, "layers = []").layers == ()


def test_every_bad_layer_is_reported(root):
    at = f"{root / 'app.toml'}: app.atlas.layers"
    assert problems(
        root,
        layer("lightning.storm_cell"),
        layer("fire.detections"),
        layer("fire.detections"),
        layer("space_weather.xray_flux"),
        '{ product = "lightning.flashes" }',
        layer("lightning.flashes", '"yes"'),
    ) == [
        (
            f"{at}[0].product: unknown product 'lightning.storm_cell', "
            "did you mean 'lightning.storm_cells'?"
        ),
        f"{at}[2].product: fire.detections is already listed",
        (
            f"{at}[3].product: space_weather.xray_flux has no Earth position, "
            "so Atlas cannot draw it"
        ),
        f"{at}[4]: requires exactly product, visible",
        f"{at}[5].visible: must be true or false",
    ]


def test_the_atlas_table_needs_the_atlas_shell(root):
    with pytest.raises(ValueError) as error:
        load(root, "layers = []", shell="plain")
    assert str(error.value) == (
        f'{root / "app.toml"}: app.atlas requires shell = "atlas"'
    )
    with pytest.raises(ValueError, match="app.atlas.layer: unknown key.*'layers'"):
        load(root, "layer = []")


def test_an_algorithm_version_is_part_of_the_product(root):
    edit(root, "storm_detection@1.0.0", "storm_detection@0.9.0")
    expected = (
        f"{LIGHTNING}: products.storm_cells.source: storm_detection declares "
        "version 1.0.0. Use derived/storm_detection@1.0.0"
    )
    # The layer that names this product is not reported again as unknown.
    assert problems(root, layer("lightning.storm_cells")) == [expected]
    assert expected in [str(problem) for problem in run(root)]


@pytest.mark.parametrize(
    "old,new,problem",
    [
        (
            "derived/storm_detection@1.0.0",
            "derived/storm_detector@1.0.0",
            "storm_cells.source: unknown algorithm 'storm_detector', did you mean",
        ),
        (
            'geometry = "outlines"',
            'geometry = "points"',
            "storm_cells.geometry: 'points' does not fit a storms result",
        ),
        (
            'source = "observations/lightning"',
            'source = "observations/fire"',
            "flashes.source: 'observations/fire' is not in sources",
        ),
        (
            'geometry = "points"',
            'geometry = "outlines"',
            "flashes.geometry: outlines need a derived storms result",
        ),
        (
            'geometry = "points"',
            'geometry = "lines"',
            "flashes.geometry: 'lines' is not valid, ",
        ),
        (
            'geometry = "points"',
            'geometry = "points"\ncomplete = 1',
            "flashes.complete: must be true or false",
        ),
        (
            'geometry = "points"',
            'geometry = "points"\nsymbl = "dot"',
            "flashes.symbl: unknown key, did you mean 'symbol'?",
        ),
        (
            'icon = "zap"',
            'icon = "zap"\nbody = "sun"',
            "flashes.geometry: a product on the Sun has no Earth position",
        ),
    ],
)
def test_a_bad_product_names_its_field(root, old, new, problem):
    edit(root, old, new)
    _, errors = load_products(root)
    assert str(errors[0]).startswith(f"{LIGHTNING}: products.{problem}")


@pytest.mark.parametrize(
    "old,new,problem",
    [
        ('symbol = "bolt"', 'symbol = "star"', "symbol: 'star' is not valid, "),
        ('symbol = "bolt"', "symbol = 5", "symbol: 5 is not valid, "),
        ('symbol = "bolt"', 'mode = "event"', "mode: 'event' is not valid, "),
        ('symbol = "bolt"', 'body = "moon"', "body: 'moon' is not valid, "),
        ('color = "#b29aff"\n', "", "color: is required"),
        (
            SOURCES,
            'sources = "observations/lightning_extra"',
            "sources: must be an array",
        ),
        (
            SOURCES,
            "sources = 4",
            "sources: must be an array",
        ),
    ],
)
def test_a_bad_study_field_is_reported_once_beside_other_problems(
    root, old, new, problem
):
    edit(root, old, new)
    found, unknown = sorted(
        problems(root, layer("lightning.flashes"), layer("fire.x")),
        key=lambda line: not line.startswith("phenomenologies/"),
    )
    assert found.startswith(f"{LIGHTNING}: {problem}")
    assert "app.atlas.layers[1].product: unknown product 'fire.x'" in unknown
