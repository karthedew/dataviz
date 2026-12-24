"""Take out of a weekly batch what the store would refuse.

`store.ingest` accepts a batch or refuses it as a whole, which is right for a batch
made by hand. One odd row from a provider must not keep the pages on an old week,
though. Each document therefore goes through the checks of the store beforehand.
"""

import json
from collections.abc import Callable

from constellation_insights.science import solar

from ..storage import store

# The lists of each document, in an order where each may refer to the ones before.
LISTS = {
    "orbits": ("satellites",),
    "stations": ("stations",),
    "solar_events": ("regions", "events"),
    "volcanoes": ("volcanoes", "reports"),
    "operations": ("records",),
}
# More bad rows than this mean that the feed has changed.
MOST_REFUSED = 20
NO_FORECAST = {"issued": None, "kp_issued": None, "days": []}


def sift(name: str, doc: dict, accepted: dict, ground: list) -> tuple[dict, dict]:
    """The document without its bad rows, and why they are bad, by list.

    `accepted` holds the documents sifted before, and `ground` the fixed networks of
    the registry, because a reading has to name a body of the same batch.
    """
    reasons = {}
    if name == "storms":
        store.storm_observations(doc)
    elif name == "volcano_events":
        for layer in ("fire", "earthquake"):
            check = _list_check(doc[layer], "records", store.observations)
            rows, why = _accepted(doc[layer]["records"], check)
            doc = doc | {layer: doc[layer] | {"records": rows}}
            reasons |= {layer: why} if why else {}
    else:
        check = _check(name, accepted, ground)
        lists = LISTS.get(name, ("records",))
        full, doc = doc, doc | {field: [] for field in lists}
        if name == "solar_events":
            try:
                check(doc)
            except (KeyError, TypeError, ValueError) as exc:
                doc, reasons["forecast"] = doc | {"forecast": NO_FORECAST}, str(exc)
        for field in lists:
            rows, why = _accepted(full[field], _list_check(doc, field, check))
            doc = doc | {field: rows}
            reasons |= {field: why} if why else {}
    return doc, reasons


def _check(name, accepted, ground) -> Callable[[dict], object]:
    if name == "operations":
        payloads = _bodies(accepted, ground)
        # The check converts the times in place.
        return lambda doc: store._operations(json.loads(json.dumps(doc)), payloads)
    if name == "solar_events":
        return _solar
    return {
        "orbits": store.orbits,
        "stations": store.ground,
        "volcanoes": store.volcano_reports,
    }.get(name, store.observations)


def _solar(doc) -> None:
    for group, payload in solar.payloads(doc).items():
        solar.dataset(group, json.loads(payload))


def _bodies(accepted, ground) -> dict[str, str]:
    """What the store reads to know the bodies, without the weight of the tracks."""
    tracks = accepted.get("orbits", {"satellites": []})["satellites"]
    satellites = [{k: sat.get(k, []) for k in ("id", "instruments")} for sat in tracks]
    sites = accepted.get("stations", {"stations": []})["stations"]
    payloads = {
        "orbits": {"satellites": satellites},
        "stations": {"stations": sites, "systems": ground},
    }
    for group in ground:
        if (source := group["source"]) != "stations":
            doc = accepted.get(source.replace("observations/", "samples/"), {})
            ids = {row.get("body", row["label"]) for row in doc.get("records", [])}
            payloads[source] = {"records": [{"label": id} for id in sorted(ids)]}
    return {key: json.dumps(value) for key, value in payloads.items()}


def _list_check(doc, field, check) -> Callable[[list], object]:
    return lambda rows: check(doc | {field: rows})


def _accepted(rows: list, check: Callable[[list], object]) -> tuple[list, str]:
    """The rows that pass together, the first of two that exclude each other, and what
    is wrong with the others. Halving keeps the search for a bad row short."""
    refused = []

    def add(kept, more):
        try:
            check([*kept, *more])
        except Exception as exc:
            if len(more) == 1:
                refused.append(str(exc) or type(exc).__name__)
                if len(refused) > MOST_REFUSED:
                    raise ValueError(
                        f"more than {MOST_REFUSED} rows are refused: {exc}"
                    ) from exc
                return kept
            half = len(more) // 2
            return add(add(kept, more[:half]), more[half:])
        return [*kept, *more]

    kept = add([], rows) if rows else []
    if not refused:
        return kept, ""
    return kept, f"{len(refused)} of {len(rows)} rows were refused: {refused[0]}"
