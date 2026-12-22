"""SOH navigation includes declared satellites without rewriting old snapshots."""

from copy import deepcopy

import numpy as np
import pytest
import xarray as xr

from constellation_insights.config.registry import load_registry
from constellation_insights.science import health


class Atlas:
    def __init__(self, bodies=(), operations=None):
        self.publication = {"end": "2026-12-18T00:00:00Z"}
        self.period = {"start": 1796947200000, "end": 1797552000000}
        self.catalog = list(bodies)
        self.readings = operations

    def bodies(self):
        return self.catalog

    def operations(self):
        return self.readings


def satellite(key, name="Declared satellite"):
    return {
        "id": key,
        "name": name,
        "group": "Example fleet",
        "agency": "Example agency",
        "phenomena": ["weather"],
        "mission": {
            "summary": "Published mission description",
            "url": "https://example.org/mission",
            "instruments": [
                {
                    "code": "TEMP",
                    "name": "Temperature sensor",
                    "slug": "temperature",
                    "description": "Radiant temperature",
                    "url": "https://example.org/sensor",
                    "health": [{"metric": "Embedded reading"}],
                    "calibration": [{"register": "Embedded calibration"}],
                }
            ],
        },
    }


def readings(body):
    return xr.Dataset(
        {
            "value": ("obs", [275.0]),
            "metric": ("obs", ["Temperature"]),
            "unit": ("obs", ["K"]),
            "register": ("obs", [""]),
            "instrument": ("obs", ["TEMP"]),
        },
        coords={
            "time": ("obs", [np.datetime64("2026-12-17T12:00:00")]),
            "body": ("obs", [body]),
        },
        attrs={"source_url": "https://example.org/readings"},
    )


def test_missing_satellite_uses_declared_metadata_without_inventing_readings(
    monkeypatch,
):
    entry = satellite("12345")
    original = deepcopy(entry)
    monkeypatch.setattr(health, "load_registry", lambda: {"12345": entry})
    data = health.collection(Atlas(), "12345")
    (body,) = data["bodies"]
    assert (body["id"], body["name"], body["kind"], body["available"]) == (
        "12345",
        "Declared satellite",
        "satellite",
        False,
    )
    assert (body["group"], body["agency"]) == ("Example fleet", "Example agency")
    assert (body["summary"], body["url"]) == (
        "Published mission description",
        "https://example.org/mission",
    )
    assert body["instruments"] == [
        {
            "code": "TEMP",
            "name": "Temperature sensor",
            "slug": "temperature",
            "description": "Radiant temperature",
            "url": "https://example.org/sensor",
        }
    ]
    assert "health" not in body
    assert data["rows"] == [] and data["sourceUrl"] == ""
    assert health.select(data, "12345")[1]["rows"] == []
    assert entry == original


def test_snapshot_metadata_takes_precedence_and_presence_does_not_imply_health(
    monkeypatch,
):
    published = {
        "id": "12345",
        "name": "Archived satellite",
        "kind": "satellite",
        "group": "Original fleet",
        "agency": "Original agency",
        "health": [],
        "instruments": [{"code": "OLD", "name": "Original sensor", "calibration": []}],
    }
    original = deepcopy(published)
    monkeypatch.setattr(health, "load_registry", lambda: {"12345": satellite("12345")})
    data = health.collection(Atlas([published]))
    assert data["bodies"] == [
        {
            "id": "12345",
            "name": "Archived satellite",
            "kind": "satellite",
            "group": "Original fleet",
            "agency": "Original agency",
            "available": True,
            "instruments": [{"code": "OLD", "name": "Original sensor"}],
        }
    ]
    assert data["rows"] == []
    assert published == original


def test_only_enabled_satellites_are_added_when_the_snapshot_is_empty():
    enabled, disabled = load_registry(), load_registry(enabled=False)
    bodies = health.collection(Atlas())["bodies"]
    assert {body["id"] for body in bodies} == set(enabled)
    assert {body["id"] for body in bodies}.isdisjoint(disabled)
    assert all(body["kind"] == "satellite" and not body["available"] for body in bodies)


def test_archived_bodies_and_readings_survive_current_registry_changes(monkeypatch):
    archived = {
        "id": "41836",
        "name": "Archived craft",
        "kind": "satellite",
        "instruments": [],
    }
    ground = {
        "id": "station",
        "name": "Fixed station",
        "kind": "ground",
        "instruments": [],
    }
    monkeypatch.setattr(health, "load_registry", dict)
    data = health.collection(Atlas([archived, ground], readings("41836")))
    assert data["bodies"] == [
        {**archived, "available": True},
        {**ground, "available": True},
    ]
    assert len(data["rows"]) == 1
    assert data["rows"][0]["body"] == "41836" and data["rows"][0]["value"] == 275.0
    assert health.select(data, "41836")[1]["rows"] == data["rows"]


def test_missing_satellite_can_be_selected_without_other_bodies_readings(monkeypatch):
    published = {
        "id": "12345",
        "name": "Recorded satellite",
        "kind": "satellite",
        "instruments": [],
    }
    monkeypatch.setattr(health, "load_registry", lambda: {"12346": satellite("12346")})
    atlas = Atlas([published], readings("12345"))
    data = health.collection(atlas)
    selected_id, selected = health.select(data, "12346")
    assert selected_id == "12346" and selected["rows"] == []
    assert health.collection(atlas, "12346")["rows"] == []
    assert len(data["rows"]) == 1
    with pytest.raises(KeyError, match="Unknown body"):
        health.collection(atlas, "unknown")
    with pytest.raises(KeyError, match="Unknown body"):
        health.select(data, "unknown")
