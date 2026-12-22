"""Satellite discovery uses real Icechunk coordinates and shared native identities."""

from copy import deepcopy

import pytest

from scripts.catalog import layout
from scripts.catalog.inventory import inventory
from scripts.catalog.satellites import satellite_assets


@pytest.fixture(scope="module")
def catalog():
    canonical = inventory(True)["assets"]
    original = deepcopy(canonical)
    selections = satellite_assets(canonical, layout.satellites())
    assert canonical == original
    return canonical, selections


def test_same_reference_and_group_with_norad_and_platform_selectors(catalog):
    assets, selections = catalog
    assert selections.keys() == layout.satellites().keys()
    for path, (name, number) in layout.satellites().items():
        selected = selections[path]
        expected = {
            "constellation_source_celestrak_gp/elements": f'norad == "{number}"',
            "constellation_source_celestrak_gp/ephemeris": f'platform == "{name}"',
            "constellation_atlas/orbits": f'satellite == "{number}"',
        }
        assert selected.keys() >= expected.keys()
        for key, asset in selected.items():
            canonical = assets[key]
            metadata = asset["metadata"]
            assert asset == canonical | {"metadata": metadata}
            assert metadata.keys() == canonical["metadata"].keys()
            assert metadata["group"] == canonical["metadata"]["group"]
            assert name in metadata["title"]
            assert {name, f"NORAD {number}"} <= set(metadata["keywords"])
            assert expected.get(key, f'platform == "{name}"') in metadata["description"]
            assert "shared group" in metadata["description"]
            assert not key.startswith("constellation_atlas/derived/")
            assert not key.startswith("constellation_atlas/solar/")
            assert "constellation_source_noaa_swpc/forecast" not in selected
            assert "constellation_atlas/observations/weather" not in selected


def test_goes_flash_rates_have_two_platforms_but_weekly_sample_only_has_one(catalog):
    _, selections = catalog
    east = selections["noaa.goes-r.goes-19"]
    west = selections["noaa.goes-r.goes-18"]
    for key in (
        "constellation_source_noaa_glm/flashes",
        "constellation_source_noaa_goes_housekeeping/readings",
        "constellation_source_noaa_swpc/flares",
        "constellation_atlas/observations/lightning_rate",
        "constellation_atlas/storms",
    ):
        assert key in east and key in west
        assert key not in selections["noaa.jpss.noaa-20"]
    for key in (
        "constellation_source_noaa_glm/weekly_sample",
        "constellation_source_noaa_glm/storm_cases",
        "constellation_atlas/observations/lightning",
    ):
        assert key in east and key not in west


def test_shared_provider_does_not_imply_a_shared_sensor(catalog):
    _, selections = catalog
    for path, (name, _) in layout.satellites().items():
        selected = selections[path]
        firms = name in {"NOAA-20", "NOAA-21", "Suomi NPP", "Aqua"}
        assert ("constellation_source_nasa_firms/detections" in selected) == firms
        assert ("constellation_atlas/observations/thermal_power" in selected) == firms
        assert ("constellation_atlas/observations/fire" in selected) == (
            name == "NOAA-20"
        )
        assert ("constellation_atlas/volcanology/fire" in selected) == (
            name == "NOAA-20"
        )
        assert ("constellation_source_nasa_cmr/granules" in selected) == (
            name in {"Aqua", "GPM Core"}
        )
        assert ("constellation_atlas/observations/landsat_scenes" in selected) == (
            name in {"Landsat 8", "Landsat 9"}
        )


def test_empty_and_missing_groups_stay_absent(catalog):
    assets, _ = catalog
    key = "constellation_source_noaa_glm/flashes"
    selected = satellite_assets({key: assets[key]}, layout.satellites())
    assert selected["noaa.goes-r.goes-19"].keys() == {key}
    assert selected["nasa.eos.aqua"] == {}
    with pytest.raises(ValueError, match="NORAD"):
        satellite_assets(assets, {"noaa.goes-r.goes-19": ("GOES-19", 51850)})
    with pytest.raises(ValueError, match="canonical"):
        satellite_assets({"wrong": assets[key]}, layout.satellites())
