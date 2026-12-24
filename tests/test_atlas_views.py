"""Earth views of a notebook's own layers: ci.ui.atlas, map, points, outlines, hull."""

import json
import re
import subprocess
import sys
from html import unescape

import marimo as mo
import pandas as pd
import pytest

import constellation_insights as ci
from constellation_insights.geography import outlines
from constellation_insights.ui import earth

FLASHES = pd.DataFrame(
    {
        "id": ["f1", "f2", "f3"],
        "lat": [-17.3, -17.4, -21.4],
        "lon": [-65.1, -65.3, -60.1],
        "time": ["2026-12-15T07:20Z", "2026-12-15T07:05Z", "2026-12-15T07:40Z"],
        "energy": [120.0, 80.0, 30.0],
    }
)
CELLS = {
    "id": ["cochabamba"],
    "outline": [[(-17, -65), (-18, -66), (-17.5, -64)]],
    "start": ["2026-12-15T07:00Z"],
    "end": ["2026-12-15T08:00Z"],
}
WINDOW = ("2026-12-15T04:00Z", "2026-12-16T04:00Z")


def ms(text):
    return int(pd.Timestamp(text).timestamp() * 1000)


def flashes(**options):
    return ci.ui.points(FLASHES, id="flashes", title="Flashes", key="id", **options)


def cells(**options):
    return ci.ui.outlines(CELLS, id="cells", title="Cells", key="id", **options)


def model(view):
    """The model inside a displayed view's own document."""
    page = unescape(re.search(r"srcdoc='([^']*)'", view.text)[1])
    return json.loads(re.search(r"initial=(\{.*?\}),textures=", page)[1])


def test_flash_time_scale_keeps_the_authored_origin_when_records_are_filtered():
    scale = (FLASHES.time.min(), FLASHES.time.max())
    filtered = ci.ui.points(
        FLASHES.iloc[:1],
        id="flashes",
        title="Flashes",
        symbol="flash",
        time_scale=scale,
    )
    shown = model(ci.ui.atlas("globe", [filtered], window=WINDOW))
    assert shown["replay"]["layers"][0]["timeScale"] == list(map(ms, scale))
    for invalid in ((scale[1], scale[0]), (scale[0],), (scale[0], "missing")):
        with pytest.raises(ValueError, match="time_scale"):
            flashes(symbol="flash", time_scale=invalid)
    with pytest.raises(ValueError, match='time_scale needs symbol="flash"'):
        flashes(time_scale=scale)


@pytest.mark.parametrize(
    ("build", "error", "message"),
    [
        (lambda: ci.ui.atlas("orbit"), ValueError, "view must be globe or tiles"),
        (
            lambda: ci.ui.atlas(trail_hours=2, window=WINDOW),
            ValueError,
            "trail_hours must be 1, 3, 6, 12 or 24",
        ),
        (
            lambda: ci.ui.atlas(layers=[flashes(), flashes()]),
            ValueError,
            "Layer ids must be unique within a view",
        ),
        (
            lambda: ci.ui.atlas(layers=[FLASHES]),
            TypeError,
            "Build each layer with ci.ui.points or ci.ui.outlines",
        ),
        (
            lambda: ci.ui.atlas(layers=[ci.ui.points(
                {"lat": [], "lon": [], "time": []}, id="x", title="X")]),
            ValueError,
            "Pass window=(start, end) when the layers have no records",
        ),
        (
            lambda: ci.ui.points(FLASHES, id="x", title="X", value="value"),
            ValueError,
            "Layer x has no column 'value'",
        ),
        (
            lambda: ci.ui.points(FLASHES.assign(lat=[1, None, 2]), id="x", title="X"),
            ValueError,
            "Layer x has 1 rows without a valid location",
        ),
        (
            lambda: ci.ui.points(FLASHES.assign(lon=[1, 200, 2]), id="x", title="X"),
            ValueError,
            "Layer x has 1 rows without a valid location",
        ),
        (
            lambda: ci.ui.points(FLASHES.assign(time=[None, "2026-12-15", "2026-12-15"]),
                                 id="x", title="X"),
            ValueError,
            "Layer x has 1 missing times",
        ),
        (
            lambda: ci.ui.points(FLASHES.assign(id=["a", "a", "b"]), id="x", title="X", key="id"),
            ValueError,
            "Layer x: record keys must be unique",
        ),
        (
            lambda: ci.ui.outlines({**CELLS, "outline": [[(1, 2), (3, 4)]]}, id="x", title="X"),
            ValueError,
            "Layer x row 0 needs at least three valid (lat, lon) vertices",
        ),
        (
            lambda: ci.ui.outlines({**CELLS, "outline": [[(1, 2), (95, 4), (3, 5)]]},
                                   id="x", title="X"),
            ValueError,
            "Layer x row 0 needs at least three valid (lat, lon) vertices",
        ),
        (
            lambda: ci.ui.outlines({**CELLS, "end": ["2026-12-15T06:00Z"]}, id="x", title="X"),
            ValueError,
            "Layer x has an outline that ends before it starts",
        ),
        (
            lambda: ci.ui.points(FLASHES.assign(v=[1, None, 3]), id="x", title="X", value="v"),
            ValueError,
            "Layer x has missing values in 'v'",
        ),
    ],
)  # fmt: skip
def test_every_mistake_has_its_own_message(build, error, message):
    with pytest.raises(error, match=f"^{re.escape(message)}$"):
        build()


def test_a_layer_without_records_shows_the_window():
    empty = ci.ui.points({"lat": [], "lon": [], "time": []}, id="fires", title="Fires")
    shown = model(ci.ui.atlas(layers=[empty], window=WINDOW))
    assert shown["replay"]["start"] < ms("2026-12-15T07:20Z") < shown["time"]
    assert shown["time"] == shown["replay"]["end"]


def test_an_author_can_focus_new_replay_content_and_choose_real_time_speed():
    shown = model(ci.ui.atlas("tiles", [flashes()], focus="storm-a", speed=60))
    assert shown["embed"]["focus"] == "storm-a"
    assert shown["replay"]["speed"] == 60
    for bad in (0, -1, float("inf"), True, "fast"):
        with pytest.raises(ValueError, match="speed"):
            ci.ui.atlas("tiles", [flashes()], speed=bad)
    for bad in ("", "x" * 201, 3):
        with pytest.raises(ValueError, match="focus"):
            ci.ui.atlas("tiles", [flashes()], focus=bad)


def test_a_view_draws_the_notebook_layers_in_time_order():
    view = ci.ui.atlas(
        "tiles", [flashes(value="energy", unit="fJ"), cells()], window=WINDOW
    )
    shown = model(view)
    assert shown["kind"] == "replay" and shown["view"] == "tiles"
    assert shown["embed"] == {"id": "atlas", "token": None}
    points, areas = shown["replay"]["layers"]
    assert points["columns"]["key"] == ["f2", "f1", "f3"]
    assert points["columns"]["value"] == [80.0, 120.0, 30.0]
    assert (points["geometry"], points["valued"], points["labelled"]) == (
        "points",
        True,
        False,
    )
    assert areas["columns"]["outline"] == [[[-17, -65], [-18, -66], [-17.5, -64]]]
    assert areas["geometry"] == "outlines" and areas["available"] is True
    # The first cursor is the newest record, and the camera shows every record.
    assert shown["time"] == ms("2026-12-15T07:40Z")
    assert shown["zoom"] >= 4 and -22 < shown["center"][0] < -16
    assert view.ci_layers == {"flashes": "id", "cells": "id"}


def test_a_layer_outside_its_coverage_is_unavailable():
    early = flashes(coverage=[("2026-12-14T00:00Z", "2026-12-14T01:00Z")])
    (layer,) = model(ci.ui.atlas("tiles", [early], window=WINDOW))["replay"]["layers"]
    assert layer["available"] is False
    assert layer["coverage"] == [[ms("2026-12-14T00:00Z"), ms("2026-12-14T01:00Z")]]


def test_a_map_centres_on_a_named_place_with_its_pin():
    shown = model(ci.ui.map("La Paz", [flashes()], window=WINDOW, zoom=6))
    assert shown["view"] == "tiles" and shown["zoom"] == 6
    assert shown["center"] == pytest.approx([-16.5, -68.15], abs=0.1)
    assert shown["place"]["name"] == "La Paz"
    place = ci.places.search("Cochabamba")
    assert model(ci.ui.map(place, window=WINDOW))["center"] == [place.lat, place.lon]
    assert model(ci.ui.map((10, 20), window=WINDOW))["place"] is None


def test_ids_name_views_and_layers():
    with pytest.raises(ValueError, match="Invalid view id"):
        ci.ui.atlas(id="Two words", window=WINDOW)
    with pytest.raises(ValueError, match="Invalid layer id"):
        ci.ui.points(FLASHES, id="1st", title="X")


def test_the_application_supplies_shared_assets_and_the_token(monkeypatch):
    monkeypatch.setattr(
        earth, "_session", lambda: ({"assets": "/assets", "imagery": False}, "secret")
    )
    view = ci.ui.atlas("tiles", [flashes()], id="map", window=WINDOW)
    page = unescape(re.search(r"srcdoc='([^']*)'", view.text)[1])
    assert model(view)["embed"] == {"id": "map", "token": "secret"}
    scripts = re.findall(r'<script src="([^"]+)"', page)
    assert all(re.fullmatch(r"/assets/[\w/.-]+\?v=\w{12}", s) for s in scripts)
    names = [s.split("?")[0] for s in scripts]
    assert names.index("/assets/host.js") < names.index("/assets/atlas-view.js")
    assert names[-1] == "/assets/app.js"
    # A 2D view never loads the globe engines. A plain shell stays on bundled imagery.
    assert not {"/assets/vendor/cesium.js", "/assets/vendor/three.js"} & set(names)
    assert "regionalImagery=null" in page or 'regionalImagery={"url":null}' in page
    globe = unescape(ci.ui.atlas("globe", [flashes()], window=WINDOW).text)
    assert "/assets/vendor/cesium.js" in globe


def test_an_earth_view_links_selections_by_its_layer_keys():
    view = ci.ui.atlas("tiles", [flashes(), cells()], window=WINDOW)
    flash = ci.ui.selection("flash", source=FLASHES, key="id")
    with pytest.raises(ValueError, match="choose layer= from 'flashes', 'cells'"):
        ci.ui.link(view, selection=flash)
    linked = ci.ui.link(view, selection=flash, layer="flashes")
    assert linked.ci_layers == view.ci_layers
    assert isinstance(view, mo.Html) and "<iframe" in linked.text


def test_hull_goes_the_short_way_across_the_antimeridian():
    lat = [10, 12, 11, 9]
    lon = [179.5, -179.5, 179.0, -179.8]
    ring = ci.ui.hull(lat, lon)
    assert ci.ui.hull is outlines.hull
    xs = [x for _, x in ring]
    # Neighbouring vertices stay close. Nothing jumps around the world.
    assert max(xs) - min(xs) < 2
    assert sorted(ring) == sorted([(10, 179.5), (12, 180.5), (11, 179.0), (9, 180.2)])
    # The outline draws in the same place on both sides of the line.
    shown = model(ci.ui.atlas("tiles", [ci.ui.outlines(
        {**CELLS, "outline": [ring]}, id="x", title="X")], window=WINDOW))  # fmt: skip
    assert abs((shown["center"][1] - 179.75 + 180) % 360 - 180) < 0.5


def test_hull_of_a_line_or_a_point():
    assert ci.ui.hull([1, 1, 1], [2, 2, 2]) == [(1, 2)]
    assert ci.ui.hull([], []) == []


def test_earth_views_need_no_store_catalog_or_server():
    code = """
import sys
import constellation_insights.ui.earth
import constellation_insights as ci
view = ci.ui.atlas("tiles", window=("2026-12-15", "2026-12-16"))
assert callable(ci.ui.atlas) and callable(ci.ui.hull), ci.ui.atlas
assert not [m for m in sys.modules if m.split(".")[0] == "constellation_data"]
loaded = [m for m in sys.modules if m.startswith("constellation_insights.")]
heavy = ("config.catalog", "server", "science", "config.declare")
assert not [m for m in loaded if any(m == "constellation_insights."+name or m.startswith("constellation_insights."+name+".") for name in heavy)], loaded
"""
    subprocess.run([sys.executable, "-c", code], check=True)


def test_records_at_one_instant_replay_the_trail_on_either_side():
    one = FLASHES.iloc[:1]
    shown = model(ci.ui.map("La Paz", [ci.ui.points(one, id="f", title="F")]))
    at = ms("2026-12-15T07:20Z")
    assert (shown["replay"]["start"], shown["time"], shown["replay"]["end"]) == (
        at - 6 * 3600000,
        at,
        at + 6 * 3600000,
    )
    same = FLASHES.assign(time="2026-12-15T07:20Z")
    shown = model(
        ci.ui.atlas(layers=[ci.ui.points(same, id="f", title="F")], trail_hours=1)
    )
    assert shown["replay"]["end"] - shown["replay"]["start"] == 2 * 3600000
    # A window the author gives must still be a span.
    with pytest.raises(ValueError, match="^window must end after it starts$"):
        ci.ui.atlas(window=(WINDOW[0], WINDOW[0]))


@pytest.mark.parametrize(
    ("build", "error", "message"),
    [
        (
            lambda: ci.ui.points(FLASHES.assign(time=["garbage", "2026-12-15", "2026-12-15"]),
                                 id="x", title="X"),
            ValueError,
            "Layer x has 1 missing times",
        ),
        (
            # Epoch numbers are ambiguous: seconds, milliseconds or nanoseconds.
            lambda: ci.ui.points(FLASHES.assign(time=[1765807200000] * 3), id="x", title="X"),
            ValueError,
            "Layer x times must be datetimes or ISO text, not numbers",
        ),
        (
            lambda: ci.ui.outlines({**CELLS, "end": [1765807200]}, id="x", title="X"),
            ValueError,
            "Layer x times must be datetimes or ISO text, not numbers",
        ),
        (
            lambda: ci.ui.points({"lat": [1, 2, 3], "lon": [2, 3, 4], "time": ["2026-12-15"]},
                                 id="x", title="X"),
            ValueError,
            "Layer x: every column needs the same number of rows",
        ),
        (
            lambda: ci.ui.points({"lat": 1, "lon": 2, "time": "2026-12-15"}, id="x", title="X"),
            TypeError,
            "Layer x needs a data frame or a mapping of columns",
        ),
        (lambda: ci.ui.atlas(window=WINDOW, zoom=float("nan")), ValueError, "zoom must be a finite number"),
        (lambda: ci.ui.atlas(window=WINDOW, zoom="5"), ValueError, "zoom must be a finite number"),
        (lambda: ci.ui.atlas(window=WINDOW, zoom=True), ValueError, "zoom must be a finite number"),
        (
            lambda: ci.ui.atlas(window=WINDOW, trail_hours=True),
            ValueError,
            "trail_hours must be 1, 3, 6, 12 or 24",
        ),
        (
            lambda: ci.ui.atlas(layers=flashes()),
            TypeError,
            "Build each layer with ci.ui.points or ci.ui.outlines",
        ),
        (
            lambda: ci.ui.atlas(layers=None, window=WINDOW),
            TypeError,
            "Build each layer with ci.ui.points or ci.ui.outlines",
        ),
        (
            lambda: ci.ui.atlas(window=WINDOW, center=(1, 2, 3)),
            ValueError,
            "center needs a latitude and longitude in degrees",
        ),
        (
            lambda: ci.ui.atlas(window=WINDOW, center=(float("nan"), 2)),
            ValueError,
            "center needs a latitude and longitude in degrees",
        ),
        (
            lambda: ci.ui.atlas(window=(*WINDOW, WINDOW[1])),
            ValueError,
            "window must be (start, end) as datetimes or ISO text",
        ),
        (
            lambda: ci.ui.atlas(window=("soon", WINDOW[1])),
            ValueError,
            "window must be (start, end) as datetimes or ISO text",
        ),
        (
            lambda: ci.ui.atlas(window=WINDOW, time="garbage"),
            ValueError,
            "time must be a datetime or ISO text",
        ),
        (
            lambda: ci.ui.points(FLASHES, id="x" * 65, title="X"),
            ValueError,
            f"Invalid layer id {'x' * 65!r}. Start with a letter and use at most 64 characters.",
        ),
    ],
)  # fmt: skip
def test_a_value_of_the_wrong_kind_has_its_own_message(build, error, message):
    with pytest.raises(error, match=f"^{re.escape(message)}$"):
        build()


def test_numbers_that_are_not_python_types_still_work():
    import numpy as np

    shown = model(ci.ui.atlas(window=WINDOW, zoom=np.int64(5), trail_hours=np.int64(3)))
    assert (shown["zoom"], shown["replay"]["hours"]) == (5, 3)


def test_a_link_needs_a_layer_keyed_like_the_selection():
    storms = ci.ui.points(FLASHES.assign(storm=["a", "b", "c"]), id="storms",
                          title="Storms", key="storm")  # fmt: skip
    unkeyed = ci.ui.points(FLASHES, id="all", title="All")
    view = ci.ui.atlas("tiles", [flashes(), storms, unkeyed, cells()], window=WINDOW)
    flash = ci.ui.selection("flash", source=FLASHES, key="id")
    with pytest.raises(ValueError, match="^ci.ui.link: layer 'storms' has the key "
                       "'storm', not 'id' of selection 'flash'.$"):  # fmt: skip
        ci.ui.link(view, selection=flash, layer="storms")
    with pytest.raises(ValueError, match="key None"):
        ci.ui.link(view, selection=flash, layer="all")
    # The choice lists only the layers that hold the selection's key.
    with pytest.raises(ValueError, match="^ci.ui.link: choose layer= from 'flashes', "
                       "'cells' for selection 'flash'.$"):  # fmt: skip
        ci.ui.link(view, selection=flash)
    alone = ci.ui.atlas("tiles", [storms, unkeyed], window=WINDOW)
    with pytest.raises(ValueError, match="^ci.ui.link: no layer of this view has the "
                       "key 'id' of selection 'flash'. Pass key= to its layer.$"):  # fmt: skip
        ci.ui.link(alone, selection=flash)
