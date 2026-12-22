"""Describe spacecraft selections in shared Icechunk groups for Huron discovery."""

import json

from constellation_insights.config.catalog import ROOT
from constellation_insights.config.declare import load
from constellation_insights.publishing.weekly import FEEDS

# Historical imports have no request to tell us their platform. These are the
# selections made by the individual collectors in scripts/observations.
_IMPORTED = {
    "noaa_glm/weekly_sample": {"GOES-19"},
    "noaa_glm/storm_cases": {"GOES-19"},
    "nasa_firms/detections_thinned": {"NOAA-20"},
    "nasa_firms/summit_pixels": {"NOAA-20"},
    "noaa_swpc/xrs_15m": {"GOES-18", "GOES-19"},
}


def _platforms(declarations):
    """Use each dataset's column mappings or request assignments, not the fleet."""
    sources = {}
    for source in declarations.sources.values():
        for group, dataset in source.datasets.items():
            column = dataset.columns.get("platform")
            if not column:
                continue
            if dataset.origin == "import":
                names = _IMPORTED.get(dataset.id, set())
            elif column.map:
                names = set(column.map.values())
            else:
                names = {
                    request.set["platform"]
                    for request in source.requests
                    if request.dataset in (None, group) and "platform" in request.set
                }
            sources[dataset.id] = names

    # Weekly reducers can restrict a feed to one spacecraft. Supplemental
    # observations retain a platform per row, including the per-platform sums.
    published = {
        "observations/lightning": {"GOES-19"},
        "observations/fire": {"NOAA-20"},
        "observations/space_weather": sources["noaa_swpc/xrs"],
        "volcanology/fire": {"NOAA-20"},
        "storms": sources["noaa_glm/flashes"],
        **{
            f"observations/{key}": sources[feed.dataset]
            for key, feed in FEEDS.items()
            if feed.label != "station"
        },
    }
    return sources, published


def _selector(reference, group, name, norad, sources, published):
    if reference.endswith("_atlas"):
        if group == "orbits":
            return "satellite", str(norad)
        allowed = published.get(group, ())
    else:
        _, marker, source = reference.rpartition("_source_")
        if not marker:
            return None
        dataset = f"{source}/{group}"
        allowed = sources.get(dataset, ())
        if dataset == "celestrak_gp/elements" and name in allowed:
            return "norad", str(norad)
    return ("platform", name) if name in allowed else None


def satellite_assets(assets, satellites):
    """Keep native identities intact and describe a filter, never a new dataset."""
    declarations, issues = load(ROOT)
    if issues:
        raise ValueError("Check source declarations before satellite discovery")
    sources, published = _platforms(declarations)
    results = {}
    for path, (name, norad) in satellites.items():
        platform = declarations.platforms.get(str(norad))
        if platform is None or platform.name != name or type(norad) is not int:
            raise ValueError(
                f"Unknown spacecraft or mismatched NORAD number for {path}"
            )
        selected = {}
        for key, asset in assets.items():
            metadata = asset["metadata"]
            group, reference = metadata["group"], asset["reference"]
            if key != f"{reference}/{group}" or asset["kind"] != "icechunk":
                raise ValueError(f"Invalid canonical Icechunk asset {key}")
            selector = _selector(reference, group, name, norad, sources, published)
            if selector is None:
                continue
            column, value = selector
            description = (
                f"Select {column} == {json.dumps(value)} in this shared group. "
                "Some snapshots may have no matching rows. "
                f"{metadata['description']}"
            )
            selected[key] = {
                **asset,
                "metadata": {
                    **metadata,
                    "title": f"{name} · {metadata['title']}",
                    "description": description,
                    "keywords": sorted(
                        {*metadata["keywords"], name, f"NORAD {norad}", column}
                    ),
                },
            }
        results[path] = selected
    return results
