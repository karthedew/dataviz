"""Published series use the same bin boundaries as each source collector."""

import json
import tomllib

import numpy as np
import pytest
import xarray as xr

from constellation_insights.config.catalog import ROOT
from constellation_insights.publishing.aggregations import compute
from constellation_insights.storage.store import SAMPLES, observations, volcano_reports

START = np.datetime64("2026-02-01T05:00:00")
CLOCK = xr.Dataset(coords={"time": [START, START + np.timedelta64(6, "h")]})


def sample(hours, values):
    return xr.Dataset(
        data_vars={"value": ("obs", values)},
        coords={"time": ("obs", START + np.array(hours, dtype="timedelta64[h]"))},
        attrs={"variable": "Temperature", "unit": "°C", "agency": "Test"},
    )


def run(dataset, **params):
    return compute(
        {"observations": dataset, "clock": CLOCK},
        {"hours": 3, "closed": "left", "statistic": "median", **params},
    )


def test_utc_edges_and_cutoff_inclusion_follow_each_source():
    data = sample([-1, 0, 1, 3, 6, 7], [100, 1, 5, 9, 2, 200])
    left = run(data)
    right = run(data, closed="right", statistic="max")
    np.testing.assert_array_equal(left.time, [START, START + np.timedelta64(3, "h")])
    np.testing.assert_array_equal(left["count"], [2, 1])
    np.testing.assert_array_equal(left.value, [3, 9])
    np.testing.assert_array_equal(right["count"], [2, 1])
    np.testing.assert_array_equal(right.value, [9, 2])


def test_threshold_distinguishes_zero_share_from_an_empty_interval():
    series = run(
        sample([0, 1, 2, 4], [-2, 0, -3, 2]), statistic="below", threshold=0, hours=2
    )
    np.testing.assert_array_equal(series.value, [50, 100, 0])
    assert series.attrs["unit"] == "%"
    empty = run(sample([-1], [-3]), statistic="below", threshold=0)
    np.testing.assert_array_equal(empty["count"], [0, 0])
    assert empty.value.isnull().all()


def test_shared_notices_count_once_but_keep_input_size_and_gaps():
    data = xr.Dataset(
        data_vars={"url": ("report", ["regional", "regional", "local"])},
        coords={"time": ("report", [START] * 3)},
    )
    result = run(data, statistic="unique_notices")
    np.testing.assert_array_equal(result["count"], [3, 0])
    np.testing.assert_array_equal(result.value, [2, np.nan])
    empty = run(data.isel(report=slice(0)), statistic="unique_notices")
    assert empty.value.isnull().all()
    assert not empty["count"].any()


def test_one_platform_is_never_mixed_with_another():
    data = sample([0, 1, 2, 4], [5, 90, 7, 80])
    data = data.assign_coords(platform=("obs", ["GOES-19", "GOES-18"] * 2))
    result = run(data, platform="GOES-19", statistic="max")
    np.testing.assert_array_equal(result.value, [7, np.nan])
    np.testing.assert_array_equal(result["count"], [2, 0])
    assert result.attrs["variable"] == "Max · Temperature · GOES-19"
    silent = run(data, platform="GOES-17")
    assert silent.value.isnull().all() and not silent["count"].any()
    with pytest.raises(ValueError, match="name their platform"):
        run(sample([0], [5]), platform="GOES-19")


def test_an_interval_with_too_few_readings_is_a_gap():
    data = sample([0, 1, 4], [5, 7, 90])
    result = run(data, fewest=2, statistic="max")
    np.testing.assert_array_equal(result.value, [7, np.nan])
    np.testing.assert_array_equal(result["count"], [2, 0])
    with pytest.raises(ValueError, match="fewest"):
        run(data, fewest=0)


@pytest.mark.parametrize(
    "params",
    [
        {"hours": 0},
        {"hours": 4},
        {"closed": "both"},
        {"statistic": "below"},
        {"statistic": "below", "threshold": np.nan},
        {"statistic": "invalid"},
        {"threshold": 0},
    ],
)
def test_invalid_configuration_fails_before_publication(params):
    with pytest.raises(ValueError):
        run(sample([1], [1]), **params)


@pytest.mark.parametrize(
    "package",
    [
        "weather_freezing",
        "lightning_energy",
        "fire_peak",
        "earthquake_peak",
        "space_weather_peak",
        "volcano_notices",
    ],
)
def test_weekly_products_cover_the_bundled_sample(package):
    path = ROOT / "algorithms" / package / "algorithm.toml"
    config = tomllib.loads(path.read_text())
    start = np.datetime64(
        json.loads((SAMPLES / "orbits.json").read_bytes())["start"].removesuffix("Z")
    )
    clock = xr.Dataset(coords={"time": [start, start + np.timedelta64(7, "D")]})
    group = config["inputs"]["observations"]
    if group == "volcanology/reports":
        data = volcano_reports(json.loads((SAMPLES / "volcanoes.json").read_bytes()))
    else:
        file = SAMPLES / "samples" / f"{group.split('/')[-1]}.json"
        data = observations(json.loads(file.read_bytes()))
    series = compute({"observations": data, "clock": clock}, config["parameters"])
    assert series.sizes["time"] * config["parameters"]["hours"] == 168
    assert series["count"].sum() == data.time.size
    assert (series.value.isnull() == (series["count"] == 0)).all()
    if group == "volcanology/reports":
        assert series.value.sum() == len(set(data.url.values))
