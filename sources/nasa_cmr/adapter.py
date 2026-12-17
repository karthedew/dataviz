# /// script
# requires-python = ">=3.14"
# dependencies = []
# ///
"""Granules from a page of NASA's Common Metadata Repository."""

import json

import numpy as np

PAGE = 2000  # page_size in source.toml, the most CMR returns at once


def decode(path, meta):
    found = entries(path)
    time, end, received = (
        np.array([entry[name].rstrip("Z") for entry in found], dtype="datetime64[us]")
        for name in ("time_start", "time_end", "updated")
    )
    return {
        "granules": {
            "time": time,
            "end": end,
            "received": received,
            "object": np.array([e["producer_granule_id"] for e in found], dtype="U"),
            "size": np.array([e["granule_size"] for e in found], dtype=float),
            "latency_s": (received - end) / np.timedelta64(1, "s"),
        }
    }


def follow(path, meta):
    if len(entries(path)) < PAGE:
        return []
    address, _, page = meta["url"].rpartition("=")
    return [{"url": f"{address}={int(page) + 1}"}]


def entries(path):
    return json.loads(path.read_text(encoding="utf-8"))["feed"]["entry"]
