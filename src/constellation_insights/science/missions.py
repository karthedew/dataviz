"""Read embedded profiles, with stable-ID lookup for pre-registry snapshots."""

from ..config.instruments import instrument_profile
from ..config.registry import load_registry


def mission_profile(sat: dict, registry: dict | None = None) -> dict:
    if "mission" in sat:
        profile = sat["mission"]
        return {
            **profile,
            "instruments": [
                instrument_profile(sensor) for sensor in profile.get("instruments", [])
            ],
        }
    if registry is None:
        registry = load_registry()
    entry = registry.get(str(sat.get("id")), {})
    profile = entry.get("mission", {})
    sensors = {
        key: sensor
        for sensor in profile.get("instruments", [])
        for key in (sensor["code"], *sensor.get("aliases", []))
    }
    return {
        "summary": profile.get("summary", ""),
        "url": profile.get("url", ""),
        "instruments": [
            instrument_profile(sensors.get(code, {"code": code}))
            for code in sat.get("instruments", entry.get("instruments", []))
        ],
    }
