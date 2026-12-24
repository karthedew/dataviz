"""Project recorded engineering data without inferring a body's health status."""

from datetime import timedelta

import numpy as np

from constellation_insights.config.registry import load_registry
from constellation_insights.science.missions import mission_profile

from .storage.history import utc


def _catalog(atlas) -> list[dict]:
    """Keep published metadata, then add enabled satellites missing this snapshot.

    Availability means presence in the snapshot, never an assessment of health.
    """
    enabled = load_registry()
    bodies = [{**body, "available": True} for body in atlas.bodies()]
    present = {body["id"] for body in bodies}
    for satellite in enabled.values():
        if satellite["id"] in present:
            continue
        profile = mission_profile(satellite, enabled)
        bodies.append(
            {
                "id": satellite["id"],
                "name": satellite["name"],
                "kind": "satellite",
                "group": satellite.get("group"),
                "agency": satellite.get("agency"),
                "phenomena": satellite.get("phenomena", []),
                "summary": profile.get("summary", ""),
                "url": profile.get("url", ""),
                "instruments": profile["instruments"],
                "available": False,
            }
        )
    # Latest readings already exist in the operational history. Keep the
    # catalog declarative so an export does not repeat every calibration.
    return [
        {
            key: value
            for key, value in body.items()
            if key not in {"health", "calibration", "instruments"}
        }
        | {
            "instruments": [
                {
                    key: value
                    for key, value in sensor.items()
                    if key not in {"health", "calibration"}
                }
                for sensor in body["instruments"]
            ]
        }
        for body in bodies
    ]


def collection(atlas, body_id: str | None = None) -> dict:
    """One body catalog and one copy of each operational sample per snapshot."""
    bodies = _catalog(atlas)
    if body_id is not None and body_id not in {body["id"] for body in bodies}:
        raise KeyError(f"Unknown body {body_id!r}")
    data = atlas.operations()
    rows = []
    if data is not None:
        if body_id is not None:
            data = data.isel(obs=data.body == body_id)
        for record in data.sortby("time").to_dataframe().to_dict("records"):
            row = {
                key: str(record.get(key, ""))
                for key in ("body", "instrument", "metric", "unit", "register")
            }
            row["time"] = int(record["time"].value // 1_000_000)
            value = record["value"]
            row["value"] = float(value) if np.isfinite(value) else None
            if isinstance(text := record.get("text"), str) and text:
                row["text"] = str(text)
            rows.append(row)
    end = utc(atlas.publication["end"])
    period = atlas.period or {
        "start": int((end - timedelta(days=7)).timestamp() * 1000),
        "end": int(end.timestamp() * 1000),
    }
    return {
        "bodies": bodies,
        "rows": rows,
        "sourceUrl": data.attrs.get("source_url", "") if data is not None else "",
        "start": period["start"],
        "end": period["end"],
    }


def select(data: dict, body_id: str | None = None) -> tuple[str, dict]:
    """Select one body's history while retaining the small navigation catalog."""
    catalog = {body["id"]: body for body in data["bodies"]}
    body_id = body_id or ("60133" if "60133" in catalog else next(iter(catalog), None))
    if body_id not in catalog:
        raise KeyError(f"Unknown body {body_id!r}")
    return body_id, {
        **data,
        "rows": [row for row in data["rows"] if row["body"] == body_id],
    }
