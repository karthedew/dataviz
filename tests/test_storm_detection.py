"""Exercise the flash clustering algorithm independently of publication."""

import json
import runpy
import tomllib
from datetime import datetime
from types import SimpleNamespace

import numpy as np
import pytest
import xarray as xr

from constellation_insights.config.catalog import ROOT
from constellation_insights.storage.store import SAMPLES, storm_observations
from constellation_insights.ui import plots

PACKAGE = ROOT / "algorithms/storm_detection"
PARAMETERS = tomllib.loads((PACKAGE / "algorithm.toml").read_text())["parameters"]
compute = runpy.run_path(str(PACKAGE / "compute.py"))["compute"]


def flashes(seconds, longitudes, region="A"):
    times = np.datetime64("2026-12-15T00:00:00") + np.array(seconds)
    return xr.Dataset(
        coords={
            "time": ("obs", times),
            "storm": ("obs", np.full(len(times), region, dtype="T")),
            "lat": ("obs", np.zeros(len(times))),
            "lon": ("obs", longitudes),
        },
        attrs={
            "storms": [
                {
                    "id": region,
                    "title": region,
                    "start": "2026-12-15T00:00:00Z",
                    "end": "2026-12-15T00:10:00Z",
                }
            ]
        },
    )


def test_cluster_radius_limits_chaining_and_gap_is_inclusive():
    # 0.2 degrees at the equator is about 22 km. The third flash is within
    # 25 km of the second but too distant from the seed to extend its group.
    data = flashes([0, 120, 125, 130, 241, 242], [0, 0.2, 0.4, 0.4, 0, 0])
    result = compute({"flashes": data}, dict(PARAMETERS, min_flashes=2))
    ids = result.storm.values
    assert ids[0] == ids[1] and ids[2] == ids[3] and ids[4] == ids[5]
    assert len(set(ids)) == 3
    assert [s["peak_per_minute"] for s in result.attrs["storms"]] == [1, 2, 2]
    assert result.attrs["storms"][0]["start"] == "2026-12-15T00:00:00Z"
    assert result.attrs["storms"][0]["end"] == "2026-12-15T00:03:00Z"


def test_seed_ties_and_microsecond_expiry_keep_exact_membership():
    # Two simultaneous seeds straddle the midpoint. At the inclusive gap the
    # midpoint joins the first seed; a microsecond beyond the gap starts anew.
    offsets = np.array(
        [0, 0, 120_000_000, 120_000_001, 240_000_000, 240_000_002, 240_000_003],
        dtype="timedelta64[us]",
    )
    data = flashes(offsets, [-0.2, 0.2, 0, 0.2, -0.2, 0.2, 0.2])
    result = compute({"flashes": data}, dict(PARAMETERS, min_flashes=2))
    assert result.source_obs.values.tolist() == [0, 2, 4, 5, 6]
    ids = result.storm.values.tolist()
    assert ids[0] == ids[1] == ids[2]
    assert ids[3] == ids[4] and ids[3] != ids[0]
    assert [event["flash_count"] for event in result.attrs["storms"]] == [3, 2]


def test_missing_times_do_not_accumulate_into_a_cluster():
    data = flashes([0, 1, 2, 3], [0, 0, 0, 0])
    times = data.time.values.copy()
    times[2:] = np.datetime64("NaT", "s")
    data = data.assign_coords(time=("obs", times))
    result = compute({"flashes": data}, dict(PARAMETERS, min_flashes=2))
    assert result.source_obs.values.tolist() == [0, 1]


def test_clustering_uses_spherical_distances_and_separate_regions():
    a = flashes([11, 20], [179.95, -179.95])
    b = flashes([10, 21], [179.95, -179.95], region="B")
    both = xr.concat([a, b], dim="obs")
    both.attrs["storms"] = a.attrs["storms"] + b.attrs["storms"]
    result = compute({"flashes": both}, dict(PARAMETERS, min_flashes=2))
    assert result.source_obs.values.tolist() == [2, 0, 1, 3]
    assert result.source_region.values.tolist() == ["B", "A", "A", "B"]
    catalog = result.attrs["storms"]
    assert len(catalog) == 2
    assert all(abs(s["center"][1]) == pytest.approx(180) for s in catalog)


def test_no_detections_yields_an_empty_catalog():
    data = flashes([0, 1], [0, 0.1])
    result = compute({"flashes": data}, PARAMETERS)
    assert result.sizes["obs"] == 0
    assert result.attrs["storms"] == []
    assert result.attrs["source_flash_count"] == 2


@pytest.mark.parametrize(
    ("key", "value"),
    [("radius_km", np.nan), ("min_flashes", 0), ("max_gap_seconds", -1)],
)
def test_invalid_parameters(key, value):
    with pytest.raises(ValueError, match=key):
        compute({"flashes": flashes([0], [0])}, {**PARAMETERS, key: value})


def test_bundled_clusters_replay_and_retain_exact_source_observations():
    original = storm_observations(json.loads((SAMPLES / "storms.json").read_bytes()))
    output = compute({"flashes": original}, PARAMETERS)
    xr.testing.assert_identical(output, compute({"flashes": original}, PARAMETERS))
    indices = output.source_obs.values
    assert 0 < len(indices) < original.sizes["obs"]
    assert np.all(np.diff(indices) > 0)
    for field in ("lat", "lon", "platform", "label", "value", "time"):
        np.testing.assert_array_equal(
            output[field].values, original[field].values[indices]
        )
    assert set(output.source_region.values) == set(original.storm.values)
    model = plots.storm_replay(SimpleNamespace(snapshot="example"), data=output).model
    choices = model["storms"]["choices"]
    assert len(choices) > len(original.attrs["storms"])
    assert len({c["id"] for c in choices}) == len(choices)
    assert len({c["title"] for c in choices}) == len(choices)
    assert sum(c["flash_count"] for c in choices) == len(indices)
    for cluster in choices:
        start = datetime.fromisoformat(cluster["start"]).timestamp() * 1000
        end = datetime.fromisoformat(cluster["end"]).timestamp() * 1000
        assert all(start <= row["time"] < end for row in cluster["rows"])
        assert (
            len(cluster["rows"]) == cluster["flash_count"] >= PARAMETERS["min_flashes"]
        )
