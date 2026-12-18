"""A testable question and a comparison for each weekly Earth notebook."""

from collections import Counter, defaultdict
from math import ceil, floor, pi
from statistics import median

DAY = 86_400_000


def weather(rows):
    # Pair within station AND solar date before comparing different climates.
    pairs = defaultdict(lambda: ([], []))
    for r in rows:
        day, ms = divmod(r["time"] + r["lon"] * 240_000, DAY)
        hour = ms / 3_600_000
        if 3 <= hour < 6 or 12 <= hour < 15:
            pairs[r["label"], day][int(hour >= 12)].append(r["value"])
    shifts = defaultdict(list)
    for (station, _), (early, late) in pairs.items():
        if early and late:
            shifts[station].append(median(late) - median(early))
    values = [median(s) for s in shifts.values()]
    if not values:
        return None
    return {
        "question": "How much does the same airport warm by afternoon?",
        "answer": f"{median(values):+.1f} °C median change across {len(values):,} airports with paired observations.",
        "method": "Subtract 03–06 from 12–15 local mean solar time on the same date. Take each airport’s median change, then weight airports equally. Cloud, wind and fronts can reverse the usual daily cycle.",
        "unit": "airports",
        "bars": [
            (label, sum(lo <= v < hi for v in values))
            for label, lo, hi in (
                ("Cooling", -float("inf"), 0),
                ("0 to <5 °C", 0, 5),
                ("5 to <10 °C", 5, 10),
                ("≥10 °C", 10, float("inf")),
            )
        ],
    }


def fire(rows):
    cells = defaultdict(set)
    for row in rows:
        cells[floor(row["lat"] / 5), floor(row["lon"] / 5)].add(row["time"] // DAY)
    days = Counter(map(len, cells.values()))
    repeated = len(cells) - days[1]
    return {
        "question": "Where does heat recur across satellite passes?",
        "answer": f"{repeated:,} of {len(cells):,} occupied 5° cells had detections on multiple UTC dates.",
        "method": "Count each grid cell once for each day with sampled thermal power. An overpass can miss a fire under cloud, and two fires or an industrial site can share a cell. Recurrence describes the area, not an individual fire’s duration.",
        "unit": "cells",
        "bars": [
            (f"{n} UTC dates" if n > 1 else "1 UTC date", days[n])
            for n in range(1, max(days) + 1)
        ],
    }


def lightning(rows):
    energy = sorted((r["value"] for r in rows if r["value"] > 0), reverse=True)
    total = sum(energy)
    if not total:
        return None

    def share(percent):
        return round(100 * sum(energy[: ceil(len(energy) * percent / 100)]) / total, 1)

    return {
        "question": "Do a few flashes dominate optical energy?",
        "answer": f"The brightest {ceil(len(energy) / 10):,} of {len(energy):,} flashes account for {share(10):g}% of the sampled energy.",
        "method": "Rank flashes by radiant energy, rounding each fraction up to a whole flash. These cumulative shares refer to light reaching GLM. Cloud scattering and the short sampling windows limit comparisons with electrical discharge energy.",
        "unit": "% energy",
        "bars": [(f"Top {n}%", share(n)) for n in (1, 5, 10, 25, 50, 100)],
    }


def earthquake(rows):
    def above(magnitude):
        return sum(r["value"] >= magnitude for r in rows)

    n3, n4 = above(3), above(4)
    answer = (
        f"{n3:,} events reached M3 and {n4:,} reached M4 — a {n3 / n4:.1f}× decrease in count."
        if n4
        else f"{n3:,} events reached M3; none reached M4 in this sample."
    )
    return {
        "question": "How quickly do larger earthquakes become rarer?",
        "answer": answer,
        "method": "Each bar includes all larger events. A Gutenberg–Richter slope of 1 would give a tenfold drop per magnitude unit. A short global sample mixes reporting thresholds, magnitude scales and aftershock sequences.",
        "unit": "events",
        "bars": [(f"M ≥ {m}", above(m)) for m in (2.5, 3, 4, 5, 6, 7)],
    }


def regional(sites):
    bars = []
    for site in sites:
        distances = [r["distance_km"] for r in site["earthquake"]]
        if not distances:
            continue
        near = sum(d <= 10 for d in distances)
        # The surrounding annulus has 24 times the area of the inner disk.
        delta = 100 * (near - (len(distances) - near) / 24) / (pi * 10**2)
        bars.append((site["name"], round(delta, 2)))
    if not bars:
        return None
    bars.sort(key=lambda pair: pair[1], reverse=True)
    return {
        "question": "Are epicenters concentrated near the summit?",
        "answer": f"{sum(value > 0 for _, value in bars)} of {len(bars)} sites with recorded earthquakes have higher density inside 10 km.",
        "method": "Subtract epicenters per 100 km² in the 10–50 km ring from the density inside 10 km. Negative values favor the outer ring. Areas can overlap and these counts alone cannot establish volcanic unrest.",
        "unit": "Δ per 100 km²",
        "bars": bars,
    }


def compare(slug, rows):
    methods = {
        "weather": weather,
        "lightning": lightning,
        "fire": fire,
        "earthquake": earthquake,
    }
    if rows and slug in methods:
        return methods[slug](rows)
