"""Historical notebooks use retained publications, never provider requests."""

from datetime import timedelta

import icechunk as ic
import numpy as np
import pytest
import xarray as xr
import zarr

from constellation_data import plots
from constellation_data.storage.history import RangeAtlas, publications, slices, utc
from constellation_data.storage.store import Atlas


@pytest.mark.parametrize(
    "entrypoint",
    (
        "dataviz.aggregations:compute",
        "constellation_insights.aggregations:compute",
        "constellation_insights.publishing.aggregations:compute",
        "constellation_data.publishing.aggregations:compute",
    ),
)
def test_published_aggregation_catalogs_rebin_at_custom_range_edges(entrypoint):
    repo = ic.Repository.create(ic.in_memory_storage())
    session = repo.writable_session("main")
    group = "derived/fire_peak/1.0.0"
    root = zarr.open_group(session.store, mode="a")
    root.attrs["products"] = [
        {
            "id": "fire_peak",
            "version": "1.0.0",
            "group": group,
            "entrypoint": entrypoint,
            "inputs": {"observations": "observations/fire", "clock": "orbits"},
            "parameters": {"hours": 1, "closed": "right", "statistic": "max"},
        }
    ]
    observations = xr.Dataset(
        {"value": ("obs", [900.0, 5.0, 7.0, 800.0])},
        coords={
            "time": (
                "obs",
                np.array(
                    [
                        "2026-12-15T00:15",
                        "2026-12-15T00:30",
                        "2026-12-15T01:30",
                        "2026-12-15T02:30",
                    ],
                    dtype="datetime64[m]",
                ),
            )
        },
        attrs={"agency": "NASA", "variable": "Radiative power", "unit": "MW"},
    )
    observations.to_zarr(
        session.store, group="observations/fire", mode="w", consolidated=False
    )
    weekly = xr.Dataset(
        {"value": ("time", [900.0, 7.0, 800.0]), "count": ("time", [2, 1, 1])},
        coords={
            "time": np.array(
                ["2026-12-15T00:00", "2026-12-15T01:00", "2026-12-15T02:00"],
                dtype="datetime64[m]",
            )
        },
        attrs={"title": "Published peak power"},
    )
    weekly.to_zarr(session.store, group=group, mode="w", consolidated=False)
    snapshot = session.commit("Published catalog before or after package migration")
    start, end = utc("2026-12-15T00:30Z"), utc("2026-12-15T02:30Z")
    view = RangeAtlas(repo, {"2026-12-16T00:00Z": snapshot}, start, end)
    selected = view.read(group)
    np.testing.assert_array_equal(selected.value.values, [5.0, 7.0])
    np.testing.assert_array_equal(selected["count"].values, [1, 1])
    np.testing.assert_array_equal(
        selected.time.values,
        np.array(["2026-12-15T00:30", "2026-12-15T01:30"], dtype="datetime64[m]"),
    )
    assert selected.attrs["title"] == "Published peak power"
    assert view.products()[0]["entrypoint"] == entrypoint


def test_month_from_overlapping_weekly_publications_preserves_each_hour_once():
    repo = ic.Repository.create(ic.in_memory_storage())
    start = utc("2026-12-15T00:00Z")
    end = start + timedelta(days=30)
    cuts = {}
    # Six overlapping seven-day windows spanning the year boundary. Each
    # publication revises every reading, so row equality cannot deduplicate.
    for day in [5, 10, 15, 20, 25, 30]:
        cutoff = start + timedelta(days=day)
        hours = np.arange(-168, 0) * np.timedelta64(1, "h")
        times = np.datetime64(cutoff.replace(tzinfo=None)) + hours
        ds = xr.Dataset(
            {"value": ("obs", np.full(168, day))}, coords={"time": ("obs", times)}
        )
        session = repo.writable_session("main")
        ds.to_zarr(
            session.store, group="observations/earthquake", mode="w", consolidated=False
        )
        # A track includes its final boundary for interpolation, unlike a reading.
        track = xr.Dataset(
            {"alt": (("satellite", "time"), np.full((1, 169), day))},
            coords={
                "satellite": ["42"],
                "time": np.append(times, times[-1] + np.timedelta64(1, "h")),
            },
            attrs={"step_seconds": 3600, "catalog": [{"id": "42"}]},
        )
        track.to_zarr(session.store, group="orbits", mode="w", consolidated=False)
        cuts[cutoff.isoformat()] = session.commit(str(day))
    selected = RangeAtlas(repo, cuts, start, end)
    rows = selected.study("earthquake")
    assert not selected.period["partial"]
    assert rows.sizes["obs"] == 720
    assert (np.diff(rows.time.values) == np.timedelta64(1, "h")).all()
    assert rows.time.values[0] == np.datetime64("2026-12-15")
    assert rows.time.values[-1] == np.datetime64("2027-01-13T23:00")
    tracks = selected.read("orbits")
    assert tracks.sizes["time"] == 721
    np.testing.assert_array_equal(tracks.time.values[:-1], rows.time.values)
    np.testing.assert_array_equal(tracks.alt.values[0, :-1], rows.value.values)
    assert tracks.time.values[-1] == np.datetime64("2027-01-14")
    with pytest.raises(ValueError, match="30 days"):
        slices(cuts, start - timedelta(minutes=1), end)


def test_regional_replay_combines_imported_and_live_instrument_metadata():
    from types import SimpleNamespace

    def source(day, **labels):
        ds = xr.Dataset(
            {"value": ("obs", [1.5])},
            coords={"time": ("obs", [np.datetime64(day)])},
        ).assign_coords({k: ("obs", [v]) for k, v in labels.items()})
        return SimpleNamespace(volcano_observations=lambda slug: ds)

    start, join, end = map(utc, ("2026-12-10", "2026-12-11", "2026-12-12"))
    view = SimpleNamespace(
        parts=[
            (start, join, source("2026-12-10", instrument="VIIRS")),
            (join, end, source("2026-12-11")),
        ]
    )
    rows = RangeAtlas.volcano_observations(view, "fire")
    assert rows.instrument.values.tolist() == ["VIIRS", ""]


def test_history_clips_plots_products_and_event_catalogs_to_the_same_range():
    atlas = Atlas(ic.Repository.create(ic.in_memory_storage()))
    start, end = utc("2026-12-11"), utc("2026-12-12T19:00-05:00")
    view = RangeAtlas(atlas.repo, publications(atlas), start, end)
    solar = plots.solar_disk(view).model
    assert len(solar["solarWind"]["speed"]) == 2 * 144
    assert all(start <= utc(e["peak"]) < end for e in solar["solarEvents"]["events"])
    assert all(start <= utc(r["time"]) < end for r in solar["kp"]["observed"])
    assert not solar["kp"]["days"]
    assert view.storms() is None or all(
        start <= utc(case["start"]) < utc(case["end"]) <= end
        for case in view.storms().attrs["storms"]
    )
    for slug in ("weather", "lightning", "fire", "earthquake", "space_weather"):
        model = plots.dashboard(view, slug, view.study(slug)).model
        raw = atlas.study(slug)
        expected = (raw.time >= np.datetime64("2026-12-11")) & (
            raw.time < np.datetime64("2026-12-13")
        )
        assert len(model["rows"]) == expected.sum().item()
        daily = model["story"]["chapters"][0]["bins"]
        assert sum(len(b["indices"]) for b in daily) == len(model["rows"])
        for product in model["products"]:
            for r in product.get("rows", []):
                assert view.period["start"] <= r["time"] < view.period["end"]
    volcano = plots.volcanology(view).model["volcanology"]
    assert volcano["end"] - volcano["start"] == 48 * 3600000
    for site in volcano["choices"]:
        for key in ("reports", "earthquake", "fire"):
            assert all(
                volcano["start"] <= r["time"] < volcano["end"] for r in site[key]
            )


def test_partial_publication_does_not_masquerade_as_thirty_days_of_observations():
    atlas = Atlas(ic.Repository.create(ic.in_memory_storage()))
    end = utc(atlas.publication["end"])
    available = publications(atlas, pinned=True)
    view = RangeAtlas(atlas.repo, available, end - timedelta(days=30), end)
    assert view.period["partial"]
    speed = plots.solar_disk(view).model["solarWind"]["speed"]
    assert len(speed) == 30 * 144 and not any(speed[: 23 * 144])
    for a, b in [(0, 0), (32, 1), (12, 10), (2, -1)]:
        with pytest.raises(ValueError):
            slices(available, end - timedelta(days=a), end - timedelta(days=b))
