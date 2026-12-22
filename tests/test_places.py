"""The notebook facade works with the same offline places as both Earth views."""

import json
from pathlib import Path

import numpy as np
import pytest
import xarray as xr

import constellation_insights as ci


def test_bundled_index_has_stable_ids_region_codes_and_population_order():
    data = json.loads((Path(ci.__file__).parent / "assets/places.json").read_bytes())
    assert data["source"] == "https://www.geonames.org/"
    assert data["license"] == "https://creativecommons.org/licenses/by/4.0/"
    cities = data["cities"]
    assert len({r[0] for r in cities}) == len(cities) > 20_000
    assert len({r[5].split(".")[0] for r in cities}) > 200
    assert cities == sorted(cities, key=lambda r: (-r[4], r[0]))
    for row in cities:
        assert len(row) in (7, 8)
        assert "DUPLICATE OF" not in row[1]
        assert row[5] in data["regions"]
        assert row[5].split(".")[0] in data["countries"]


def test_names_codes_and_stored_ids_refer_to_the_same_place():
    denver = ci.places.search("Denver, Colorado")
    assert denver.label == "Denver, Colorado, United States"
    assert denver.id == 5419384
    assert denver == ci.places.get(denver.id)
    assert denver == ci.places.search("denver CO")
    assert denver == ci.places.search(" DENVER, co, US ")
    assert denver == ci.places.search(denver.label)
    assert ci.places.get(-1) is None


def test_ambiguous_names_and_accented_alternatives():
    first, second = ci.places.suggest("Paris", limit=2)
    assert first.country == "France"
    assert first.capital
    assert second == ci.places.search("Paris, Texas")
    assert ci.places.search("London, Canada").region == "Ontario"
    assert ci.places.search("London").country == "United Kingdom"
    assert ci.places.search("New York NY").id == 5128581
    assert ci.places.search("Sao Paulo").name == "São Paulo"
    assert ci.places.search("Koeln") == ci.places.search("Köln")
    assert ci.places.search("Singapore").label == "Singapore"
    assert ci.places.search("Den") is not None
    assert ci.places.suggest("Paris", limit=0) == []


@pytest.mark.parametrize("query", ["", " , ", "...", "91,-122", "-5 -181", "Paris,ZZ"])
def test_no_result(query):
    assert ci.places.search(query) is None
    assert ci.places.suggest(query) == []


def test_coordinates_are_latitude_first_and_have_no_geonames_id():
    point = ci.places.search(" 39.73915, -104.98470 ")
    assert point == ci.places.search("+39.73915 -104.9847")
    assert point.name == point.label == "39.73915, -104.9847"
    assert (point.lat, point.lon, point.id) == (39.73915, -104.9847, None)
    assert ci.places.search("90,180").lat == 90


@pytest.fixture
def sample():
    return xr.Dataset(
        {"energy": ("flash", [1, 2, 3, 4, 5, 6])},
        coords={
            "observation_id": ("flash", ["a", "b", "c", "d", "e", "f"]),
            "lat": ("flash", [0, 0, 0, np.nan, 0, -360]),
            "lon": ("flash", [-179.9, 179.9, 179, 0, np.inf, 179.9]),
        },
        attrs={"release": "R8"},
    )


def test_radius_crosses_dateline_and_keeps_ids_and_order(sample):
    origin = ci.places.search("0, 179.9")
    local = ci.places.within(sample, origin, radius_km=25)
    assert local.observation_id.values.tolist() == ["a", "b"]
    assert local.energy.values.tolist() == [1, 2]
    np.testing.assert_allclose(local.distance_km, [22.239, 0], atol=0.001)
    assert local.distance_km.attrs["units"] == "km"
    assert local.attrs == sample.attrs
    assert "distance_km" not in sample
    radius = local.distance_km.values[0]
    assert ci.places.within(sample, origin, radius_km=radius).identical(local)
    wide = ci.places.within(sample, origin, radius_km=20_100)
    assert wide.observation_id.values.tolist() == ["a", "b", "c"]
    empty = ci.places.within(sample, ci.places.search("Denver"), radius_km=100)
    assert empty.sizes["flash"] == 0
    assert empty.distance_km.dims == ("flash",)


def test_radius_rejects_bad_inputs_and_preserves_existing_distances(sample):
    p = ci.places.search("London")
    for radius in [0, -1, True, float("inf"), np.nan, "50"]:
        with pytest.raises(ValueError, match="radius_km"):
            ci.places.within(sample, p, radius_km=radius)
    with pytest.raises(TypeError, match="Place"):
        ci.places.within(sample, None, radius_km=10)
    with pytest.raises(ValueError, match="WGS84"):
        ci.places.Place("invalid", 0, 181)
    for invalid in [
        sample.drop_vars("lon"),
        sample.assign_coords(lat=("other", [0])),
        sample.assign_coords(lat=5, lon=10),
        sample.assign_coords(lat=("flash", ["0"] * 6)),
    ]:
        with pytest.raises(ValueError, match="lat and lon"):
            ci.places.within(invalid, p, radius_km=10)
    with pytest.raises(ValueError, match="distance_km"):
        ci.places.within(sample.assign(distance_km=42), p, radius_km=10)
