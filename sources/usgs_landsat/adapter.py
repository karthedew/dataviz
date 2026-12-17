# /// script
# requires-python = ">=3.14"
# dependencies = []
# ///
"""Landsat scenes from a page of the USGS STAC catalog."""

import json
import re

import numpy as np


def decode(path, meta):
    scenes = json.loads(path.read_text(encoding="utf-8"))["features"]
    facts = [scene["properties"] for scene in scenes]
    centres = [centre(scene["geometry"]) for scene in scenes]
    time, created, updated = (
        np.array([fact[name].rstrip("Z") for fact in facts], dtype="datetime64[us]")
        for name in ("datetime", "created", "updated")
    )
    cloud = numbers(facts, "eo:cloud_cover")
    return {
        "scenes": {
            "scene": texts(facts, "landsat:scene_id"),
            "time": time,
            "lat": np.array([lat for lat, _ in centres]),
            "lon": np.array([lon for _, lon in centres]),
            "platform": texts(facts, "platform"),
            "product": np.array([scene["id"] for scene in scenes], dtype="U"),
            "created": created,
            "updated": updated,
            "latency_s": (created - time) / np.timedelta64(1, "s"),
            "cloud_cover": np.where(cloud < 0, np.nan, cloud),  # -1 is unknown
            "sun_elevation": numbers(facts, "view:sun_elevation"),
            "geometric_rmse": numbers(facts, "accuracy:geometric_rmse"),
            "correction": texts(facts, "landsat:correction"),
            "tier": texts(facts, "landsat:collection_category"),
            "path": texts(facts, "landsat:wrs_path"),
            "row": texts(facts, "landsat:wrs_row"),
        }
    }


def follow(path, meta):
    """The next page, under the first page's address. The address the catalog offers
    drops `fields`, and every page would then be twelve times as large."""
    links = json.loads(path.read_text(encoding="utf-8"))["links"]
    first = meta["url"].partition("&next=")[0]
    return [
        {"url": f"{first}&next={re.search('[?&]next=([^&]+)', link['href'])[1]}"}
        for link in links
        if link["rel"] == "next"
    ]


def texts(facts, name):
    return np.array([fact[name] for fact in facts], dtype="U")


def numbers(facts, name):
    return np.array([fact.get(name) for fact in facts], dtype=float)


def centre(geometry):
    """Average the four corners as directions, which works across the date line.

    A scene on the date line comes in two parts. The points where it was cut lie at
    exactly 180 degrees and are not corners.
    """
    parts = geometry["coordinates"]
    if geometry["type"] == "Polygon":
        parts = [parts]
    corners = {tuple(point) for part in parts for point in part[0]}
    if len(parts) > 1:
        corners = {(lon, lat) for lon, lat in corners if abs(lon) != 180}
    lon, lat = np.radians(sorted(corners)).T
    x = np.mean(np.cos(lat) * np.cos(lon))
    y = np.mean(np.cos(lat) * np.sin(lon))
    z = np.mean(np.sin(lat))
    return np.degrees(np.arctan2(z, np.hypot(x, y))), np.degrees(np.arctan2(y, x))
