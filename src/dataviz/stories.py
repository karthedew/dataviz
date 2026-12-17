"""Weekly notebook summaries with the exact source rows behind each bar."""

from bisect import bisect_right
from collections import defaultdict
from datetime import UTC, datetime
from itertools import pairwise

STORY_TITLES = {
    "earthquake": "A week of earthquakes",
    "weather": "Air temperatures at airports",
    "fire": "Heat seen from orbit",
    "lightning": "The light of a flash",
    "space_weather": "A week in solar X-rays",
}


def _groups(rows, key):
    groups = defaultdict(list)
    for i, row in enumerate(rows):
        groups[key(row)].append(i)
    return groups


def _bar(label, indices, value=None):
    return {
        "label": label,
        "value": len(indices) if value is None else value,
        "indices": indices,
    }


def _chapter(title, text, metric, bins, focus=None):
    return {
        "title": title,
        "text": text,
        "metric": metric,
        "bins": bins,
        "focus": focus,
    }


def _count(n, noun):
    suffix = "" if n == 1 else "es" if noun == "flash" else "s"
    return f"{n:,} {noun}{suffix}"


def _utc(row):
    return datetime.fromtimestamp(row["time"] / 1000, UTC)


def _daily(kind, rows):
    units = {"fire": "MW", "lightning": "fJ", "space_weather": "µW/m²"}
    groups = _groups(rows, lambda r: _utc(r).date())
    bins = [
        _bar(
            f"{day:%b} {day.day}",
            ids,
            max(rows[i]["value"] for i in ids) if kind in units else len(ids),
        )
        for day, ids in sorted(groups.items())
    ]
    peak = max(bins, key=lambda b: b["value"])
    date = peak["label"]
    if kind == "earthquake":
        title = f"USGS recorded {_count(len(rows), 'earthquake')}"
        text = f"The daily count peaked at {peak['value']:,} on {date}. The largest earthquake in the sample reached magnitude {max(r['value'] for r in rows):g}."
        metric = "Earthquakes per UTC day"
    elif kind == "weather":
        sites = len({r["label"] for r in rows})
        title = f"{_count(len(rows), 'report')} from {_count(sites, 'airport')}"
        text = "The sample includes up to one temperature report per airport every three hours."
        metric = "Temperature reports per UTC day"
    else:
        unit = units[kind]
        title = (
            f"Peak of {peak['value']:,.3f}".rstrip("0").rstrip(".")
            + f" {unit} on {date}"
        )
        text = {
            "fire": "The sample keeps the strongest VIIRS hotspot per 5° cell every six hours, including possible volcanic heat and gas flares.",
            "lightning": "The daily maximum comes from a sample of up to 110 flashes per selected 20-second interval.",
            "space_weather": "Each daily maximum comes from the 15-minute peaks measured across the solar disk.",
        }[kind]
        metric = f"Daily peak ({unit}) · UTC"
    return _chapter(
        title, text + " The first and last UTC days may be incomplete.", metric, bins
    )


def _frequency(kind, rows):
    levels, threshold, noun, unit, metric = {
        "earthquake": (
            [2.5, 3, 3.5, 4, 4.5, 5, 5.5],
            5,
            "earthquake",
            "M",
            "Earthquakes by minimum magnitude",
        ),
        "fire": (
            [0, 5, 10, 25, 50, 100, 500],
            100,
            "detection",
            "MW",
            "Detections by minimum power (MW)",
        ),
        "lightning": (
            [0, 10, 50, 100, 250, 500, 1000],
            1000,
            "flash",
            "fJ",
            "Flashes by minimum energy (fJ)",
        ),
        "space_weather": (
            [0, 0.25, 0.5, 1, 2, 5, 10],
            1,
            "peak",
            "µW/m²",
            "Peaks by minimum flux (µW/m²)",
        ),
    }[kind]
    bins = [
        _bar(f"≥ {level:,}", [i for i, r in enumerate(rows) if r["value"] >= level])
        for level in levels
    ]
    focus = levels.index(threshold)
    count = bins[focus]["value"]
    target = (
        f"measured M{threshold}" if kind == "earthquake" else f"at {threshold:,} {unit}"
    )
    return _chapter(
        f"{_count(count, noun)} {target} or higher",
        f"That’s {count / len(rows):.1%} of the sample. Each bar counts every reading at or above its threshold.",
        metric,
        bins,
        focus if count else None,
    )


def _time_of_day(rows):
    """Allow sparse notebook subsets with no coordinates or consecutive times."""
    groups = _groups(rows, lambda r: _utc(r).hour // 4)
    bins = [_bar(f"{k * 4:02}–{k * 4 + 4:02} UTC", groups[k]) for k in range(6)]
    focus = max(range(6), key=lambda i: bins[i]["value"])
    return _chapter(
        f"Most readings at {bins[focus]['label']}",
        "Each bar combines the same four hours across all dates. Coverage depends on the sampling schedule.",
        "Readings by time of day",
        bins,
        focus,
    )


def _locations(rows):
    if all(r.get("depth_km") is not None for r in rows):
        cuts = [10, 30, 70, 150, 300]
        labels = ["<10", "10 to <30", "30 to <70", "70 to <150", "150 to <300", "≥300"]
        groups = _groups(rows, lambda r: bisect_right(cuts, r["depth_km"]))
        focus = max(groups)
        deepest = max(r["depth_km"] for r in rows)
        title = f"The deepest earthquake reached {deepest:,.1f} km"
        text = "Nearby epicenters can mark earthquakes that began hundreds of kilometers apart vertically. USGS may revise depth estimates."
        metric = "Earthquakes by depth (km)"
    elif all(r.get("lat") is not None for r in rows):
        labels = ["60–90° S", "30–60° S", "0–30° S", "0–30° N", "30–60° N", "60–90° N"]
        groups = _groups(rows, lambda r: bisect_right([-60, -30, 0, 30, 60], r["lat"]))
        focus = max(groups, key=lambda k: len(groups[k]))
        title = f"{_count(len(groups[focus]), 'observation')} at {labels[focus]}"
        text = "This latitude band contains the most observations. Differences in area and sensor coverage affect the count in each band."
        metric = "Observations by latitude"
    else:
        return _time_of_day(rows)
    bins = [_bar(label, groups[i]) for i, label in enumerate(labels)]
    return _chapter(title, text, metric, bins, focus)


def _group_counts(groups, labels, classify):
    # A bar can count locations while selecting every reading at those locations.
    bins = [_bar(label, [], 0) for label in labels]
    for ids in groups.values():
        bar = bins[classify(ids)]
        bar["indices"].extend(ids)
        bar["value"] += 1
    return bins


def _repeated_heat(rows):
    if any(r.get("lat") is None or r.get("lon") is None for r in rows):
        return _time_of_day(rows)
    cells = _groups(rows, lambda r: (r["lat"] // 5, r["lon"] // 5))
    bins = _group_counts(
        cells,
        ["1", "2–4", "5–9", "10–14", "15–19", "20+"],
        lambda ids: bisect_right([2, 5, 10, 15, 20], len(ids)),
    )
    focus = max(i for i, b in enumerate(bins) if b["value"])
    return _chapter(
        f"Up to {_count(max(map(len, cells.values())), 'detection')} per cell",
        f"Hotspots appeared in {_count(len(cells), 'grid cell')}. Repeated detections in one 5° cell can come from different heat sources.",
        "Grid cells by detection count",
        bins,
        focus,
    )


def _weather(rows):
    stations = _groups(rows, lambda r: r["label"])

    def freezing(ids):
        n = sum(rows[i]["value"] < 0 for i in ids)
        return 0 if not n else 1 + 4 * n // len(ids)

    bins = _group_counts(
        stations,
        ["0%", ">0 to <25%", "25 to <50%", "50 to <75%", "75 to <100%", "100%"],
        freezing,
    )
    focus = max(i for i, b in enumerate(bins) if b["value"])
    cold = _chapter(
        f"{_count(len(stations) - bins[0]['value'], 'airport')} recorded subzero temperatures",
        "Each bar groups airports by the share of their sampled reports below 0 °C. Gaps can hide short cold spells.",
        "Airports by share below freezing",
        bins,
        focus,
    )
    spans = []
    for name, ids in stations.items():
        values = [rows[i]["value"] for i in ids]
        spans.append(_bar(name, ids, round(max(values) - min(values), 3)))
    spans.sort(key=lambda b: b["value"], reverse=True)
    top = spans[0]
    return cold, _chapter(
        f"A {top['value']:g} °C range at {top['label']}",
        "These airports had the widest gaps between their warmest and coldest reports. Gaps in coverage can narrow the observed range.",
        "Temperature range (°C)",
        spans[:6],
        0,
    )


def _changes(rows):
    changes = []
    for i, j in pairwise(sorted(range(len(rows)), key=lambda k: rows[k]["time"])):
        # Missing quarters can arise from notebook filters or feed gaps.
        if rows[j]["time"] // 900_000 - rows[i]["time"] // 900_000 != 1:
            continue
        delta = rows[j]["value"] - rows[i]["value"]
        direction = "↑" if delta > 0 else "↓" if delta < 0 else "·"
        label = f"{_utc(rows[j]):%b %d %H:%M} {direction}"
        changes.append(_bar(label, [i, j], abs(delta)))
    if not changes:
        return _time_of_day(rows)
    changes.sort(key=lambda b: b["value"], reverse=True)
    a, b = (rows[k]["value"] for k in changes[0]["indices"])
    return _chapter(
        f"From {a:.3f} to {b:.3f} µW/m²",
        "Bars rank absolute changes between adjacent 15-minute peaks. The arrow shows direction at the second reading.",
        "Flux change (µW/m²) · UTC",
        changes[:6],
        0,
    )


def weekly_story(kind: str, rows: list[dict]) -> dict:
    """Summarize exactly the rows shown by this run of the dashboard notebook."""
    if not rows:
        raise ValueError("A story needs at least one reading")
    if kind == "weather":
        second, third = _weather(rows)
    else:
        second = _frequency(kind, rows)
        third = {"fire": _repeated_heat, "space_weather": _changes}.get(
            kind, _locations
        )(rows)
    return {
        "title": STORY_TITLES[kind],
        "chapters": [_daily(kind, rows), second, third],
    }
