"""Read embedded profiles, with stable-ID lookup for pre-registry snapshots."""

from .registry import load_registry


def mission_profile(sat: dict, registry: dict | None = None) -> dict:
    if "mission" in sat:
        return sat["mission"]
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
            sensors.get(code, {"code": code, "name": "", "description": ""})
            for code in sat.get("instruments", entry.get("instruments", []))
        ],
    }
