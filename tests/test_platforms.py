from dataclasses import replace
from pathlib import Path

import numpy as np
import xarray as xr

from constellation_insights.config.declare import Column, Dataset, Request, load
from constellation_insights.config.platforms import feeds, narrow, orbiters, tracks

ROOT = Path(__file__).parents[1]
PLATFORMS = load(ROOT)[0].platforms
SOURCES = load(ROOT)[0].sources


def test_the_fleet_is_the_us_one():
    assert {id: p.name for id, p in orbiters(PLATFORMS).items()} == {
        "60133": "GOES-19",
        "51850": "GOES-18",
        "43013": "NOAA-20",
        "54234": "NOAA-21",
        "37849": "Suomi NPP",
        "27424": "Aqua",
        "39084": "Landsat 8",
        "49260": "Landsat 9",
        "39574": "GPM Core",
        "36395": "SDO",
    }
    others = {p.name: p.location for p in PLATFORMS.values() if p.location != "orbit"}
    assert others == {
        "SOLAR-1": "l1",
        "ACE": "l1",
        "IMAP": "l1",
        "METAR airports": "ground",
        "USGS seismic network": "ground",
        "USGS volcano observatories": "ground",
        "IU seismographs": "ground",
        "NOAA SWPC": "ground",
    }


def test_x_ray_readings_belong_to_exis():
    sensors = {i.code: i.aliases for i in PLATFORMS["60133"].instruments}
    assert sensors["EXIS"] == ("XRS",)
    assert {"SEISS", "MAG"} <= sensors.keys()


def test_each_celestrak_query_is_asked_once_and_only_for_enabled_satellites():
    assert feeds(PLATFORMS) == {
        "GROUP=weather": ["60133", "51850", "43013", "54234"],
        "CATNR=37849": ["37849"],
        "GROUP=resource": ["27424", "39084", "49260", "39574"],
        "CATNR=36395": ["36395"],
    }


def test_only_orbiting_satellites_with_rows_get_a_track():
    names = ["GOES-19", "SOLAR-1", "Himawari-9", "GOES-19"]
    rows = xr.Dataset(
        {"lat": ("obs", [0.0, 1.0, 2.0, 3.0])},
        {"platform": ("obs", np.array(names, dtype="T"))},
    )
    found = tracks(PLATFORMS, rows)
    assert list(found) == ["60133"]
    assert found["60133"].lat.values.tolist() == [0, 3]


def test_a_request_must_say_whose_data_it_asks_for():
    def source(request):
        columns = {"platform": Column(const="GOES-19")}
        shared = {"title": "Demo", "frame": "space", "key": ("time",), "primary": "x"}
        goes = {"platforms": {"GOES-19": "GOES-19"}}
        on = Dataset("demo/on", **shared, **goes, columns=columns)
        columns = {"platform": Column(const="NOAA-20")}
        off = Dataset("demo/off", **shared, **goes, columns=columns)
        source = SOURCES["usgs_landsat"]
        datasets = {"on": on, "off": off}
        return replace(source, id="demo", requests=(request,), datasets=datasets)

    unclear = Request("json", urls=("https://example.gov/all.json",))
    kept, (error,) = narrow(source(unclear))
    assert (error.file, error.key) == ("sources/demo/source.toml", "request[0]")
    assert "['off']" in error.problem and "set = { platform" in error.problem
    for about, asked in (
        ({"dataset": "on"}, 1),
        ({"dataset": "off"}, 0),
        ({"set": {"platform": "GOES-19"}}, 1),
        ({"set": {"platform": "NOAA-20"}}, 0),
        ({"each": {"platform": ("GOES-19", "NOAA-20")}}, 1),
        ({"each": {"platform": ("NOAA-20",)}}, 0),
    ):
        kept, errors = narrow(source(replace(unclear, **about)))
        assert (len(kept.requests), errors) == (asked, []), about
