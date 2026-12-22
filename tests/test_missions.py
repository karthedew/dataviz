import json

from constellation_insights.config.catalog import ROOT
from constellation_insights.science.missions import mission_profile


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
    assert unknown == {
        "code": "NEW",
        "name": "",
        "slug": "new",
        "description": "",
        "url": "",
    }


def test_new_platform_preserves_codes_without_assuming_a_mission():
    sat = {"name": "GOES-19", "id": "unknown", "instruments": ["LI"]}
    assert mission_profile(sat) == {
        "summary": "",
        "url": "",
        "instruments": [
            {"code": "LI", "name": "", "slug": "li", "description": "", "url": ""}
        ],
    }
    assert mission_profile({})["instruments"] == []


def test_legacy_embedded_profiles_gain_optional_metadata_without_mutating_the_snapshot():
    sat = {
        "mission": {
            "summary": "Archived mission",
            "url": "",
            "instruments": [
                {"code": "TIRS-2", "name": "Thermal sensor", "aliases": ["TIRS"]}
            ],
        }
    }
    profile = mission_profile(sat)
    assert profile["instruments"] == [
        {
            "code": "TIRS-2",
            "name": "Thermal sensor",
            "slug": "tirs-2",
            "description": "",
            "url": "",
            "aliases": ["TIRS"],
        }
    ]
    assert "slug" not in sat["mission"]["instruments"][0]


def test_explicit_instrument_metadata_survives_embedded_profiles():
    sat = {
        "mission": {
            "instruments": [
                {
                    "code": "GLM",
                    "name": "Lightning mapper",
                    "slug": "lightning-mapper",
                    "description": "Flashes",
                    "url": "https://example.org/glm",
                }
            ]
        }
    }
    assert mission_profile(sat) == sat["mission"]
