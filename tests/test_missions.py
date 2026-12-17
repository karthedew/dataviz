import json

from dataviz.catalog import ROOT
from dataviz.missions import mission_profile


def test_missions_explain_the_sensors_in_the_bundled_orbit_snapshot():
    satellites = json.loads((ROOT / "data/orbits.json").read_bytes())["satellites"]
    featured = []
    for sat in satellites:
        profile = mission_profile(sat)
        if not profile["summary"]:
            continue
        featured.append(sat["id"])
        assert profile["url"].startswith("https://")
        sensors = profile["instruments"]
        codes = ["OLI-2", "TIRS-2"] if sat["id"] == "49260" else sat["instruments"]
        assert [s["code"] for s in sensors] == codes
        assert all(s["name"] and s["description"] for s in sensors)
    assert len(featured) >= 12


def test_landsat_9_uses_its_sensor_generation_without_changing_the_group():
    sat = {"id": "49260", "instruments": ["OLI", "TIRS"]}
    oli, tirs = mission_profile(sat)["instruments"]
    assert oli["name"] == "Operational Land Imager 2"
    assert tirs["name"] == "Thermal Infrared Sensor 2"
    assert sat["instruments"] == ["OLI", "TIRS"]


def test_profiles_match_stable_ids_and_only_describe_selected_sensors():
    profile = mission_profile({"id": 60133, "instruments": ["GLM", "NEW"]})
    assert "GOES East" in profile["summary"]
    glm, unknown = profile["instruments"]
    assert glm["name"] == "Geostationary Lightning Mapper"
    assert unknown == {"code": "NEW", "name": "", "description": ""}


def test_new_platform_preserves_codes_without_assuming_a_mission():
    sat = {"name": "GOES-19", "id": "unknown", "instruments": ["LI"]}
    assert mission_profile(sat) == {
        "summary": "",
        "url": "",
        "instruments": [{"code": "LI", "name": "", "description": ""}],
    }
    assert mission_profile({})["instruments"] == []
