"""Elements collected before a column was added stay readable and are completed."""

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest
from test_fetch import Feed

from constellation_insights.collection import fetch, pipeline
from constellation_insights.config.declare import load
from constellation_insights.storage import lake
from constellation_insights.storage.contract import build

ELEMENTS = Path(__file__).with_name("payloads") / "adapters/celestrak.json"
NOW = datetime(2026, 12, 17, 5, 45, tzinfo=UTC)
ADDED = ("object_id", "inclination", "eccentricity")


@pytest.fixture
def feed(monkeypatch, tmp_path):
    feed = Feed()
    monkeypatch.setattr(fetch, "HTTPSConnection", feed.connect)
    monkeypatch.setattr(pipeline, "find_spec", lambda _: None)
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_LAKE", str(tmp_path / "lake"))
    elements = json.loads(ELEMENTS.read_bytes())

    def answer(handler):
        norad = handler.path.partition("CATNR=")[2].partition("&")[0]
        return 200, json.dumps([elements[norad]]).encode()

    feed.answers["celestrak.org/NORAD/elements/gp.php"] = answer
    yield elements
    feed.close()


def test_a_lake_from_before_the_new_columns_is_completed(feed):
    decls = load(pipeline.ROOT)[0].sources["celestrak_gp"].datasets
    full = decls["elements"]
    columns = {name: c for name, c in full.columns.items() if name not in ADDED}
    narrow = replace(full, columns=columns)
    epochs = ["2026-12-01T00:00:00", feed["43013"]["EPOCH"]]
    one = dict.fromkeys(("mean_motion", "bstar", "perigee", "apogee"), np.ones(2))
    old = {"time": np.array(epochs, object), **one}
    old |= {name: np.array(["43013"] * 2, object) for name in ("platform", "norad")}
    rows, rejects = build(narrow, old)
    assert not rejects
    batch, decls = {"elements": rows}, {"elements": narrow}
    lake.write("celestrak_gp", batch, decls, meta={})

    result = pipeline.run_once("celestrak_gp", now=NOW)
    assert (result.state, result.error) == ("ok", None)
    where = [("norad", "==", "43013")]
    sent = feed["43013"]
    stored = lake.Lake().read("celestrak_gp/elements", where=where)
    assert stored["object_id"].values.tolist() == ["", sent["OBJECT_ID"]]
    assert stored["inclination"].attrs["units"] == "degrees"
    assert np.isnan(stored["inclination"].values[0])
    assert stored["inclination"].values[1] == sent["INCLINATION"]
    assert stored["eccentricity"].values[1] == sent["ECCENTRICITY"]
