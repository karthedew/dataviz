"""Describe Icechunk groups from one publication and the populated source archives."""

import argparse
import json
import os
from collections import defaultdict

import zarr

from constellation_insights.config.catalog import PAGES, ROOT
from constellation_insights.config.declare import load
from constellation_insights.publishing.products import load_algorithms
from constellation_insights.publishing.weekly import FEEDS
from constellation_insights.storage import huron, polaris
from constellation_insights.storage.lake import Lake
from constellation_insights.storage.store import Atlas

# Source candidates for the weekly reducers. Some reducers can fill gaps with
# imports. This list describes the method, not which rows a given run used.
SOURCES = {
    "orbits": ("celestrak_gp/elements", "celestrak_gp/ephemeris"),
    "stations": ("earthscope_iu/stations",),
    "observations/weather": ("iem_metar/reports", "iem_metar/reports_3h"),
    "observations/lightning": ("noaa_glm/flashes", "noaa_glm/weekly_sample"),
    "observations/fire": ("nasa_firms/detections", "nasa_firms/detections_thinned"),
    "observations/earthquake": ("usgs_quakes/events",),
    "observations/space_weather": ("noaa_swpc/xrs", "noaa_swpc/xrs_15m"),
    "storms": ("noaa_glm/flashes", "noaa_glm/granules"),
    "solar/flares": ("noaa_swpc/flares", "noaa_swpc/regions"),
    "solar/regions": ("noaa_swpc/regions",),
    "solar/forecast": ("noaa_swpc/forecast",),
    "solar/kp": ("noaa_kp/observations",),
    "solar/kp_3h": ("noaa_swpc/kp_3h",),
    "solar/kp_forecast": ("noaa_swpc/forecast", "noaa_kp/outlook"),
    "solar/kp_outlook": ("noaa_kp/outlook",),
    "volcanology/reports": ("usgs_hans/notices", "usgs_hans/volcanoes"),
    "volcanology/fire": ("nasa_firms/detections", "nasa_firms/summit_pixels"),
    "volcanology/earthquake": ("usgs_quakes_all/events", "usgs_quakes/events"),
    **{f"observations/{key}": (feed.dataset,) for key, feed in FEEDS.items()},
    "observations/lightning_rate": ("noaa_glm/flashes", "noaa_glm/granules"),
}


def describe(atlas, lake, prefix):
    """Keep changing pins out of immutable Huron descriptions and relationships."""
    declarations, issues = load(ROOT)
    if issues:
        raise ValueError(
            "Source declaration errors. Run constellation-insights validate before discovery."
        )
    repo = f"{prefix}_atlas"
    groups = None
    if atlas is not None:
        groups = zarr.open_group(atlas.session.store, mode="r", use_consolidated=False)
        hashes = groups.attrs["inputs"]
        models = atlas.products()
    else:
        hashes = dict.fromkeys(SOURCES)
        models = [a.catalog_entry(hashes) for a in load_algorithms()]
    studies = defaultdict(set)
    primary = {}
    events = {}
    for slug, page in PAGES.items():
        primary[page.sources[0]] = page
        for group in page.sources:
            studies[group].add(slug)
            for source in SOURCES.get(group, ()):
                studies[source].add(slug)
        for event in page.events:
            events[event.group] = event

    assets, edges = {}, []

    def add(reference, group, title, category, level, notes, pages, **extra):
        key = f"{reference}/{group}"
        if key in assets:
            raise ValueError(f"Duplicate group {key}")
        assets[key] = {
            "reference": reference,
            "kind": "icechunk",
            "level": level,
            "metadata": {
                "group": group,
                "title": title,
                "category": category,
                "description": notes,
                "keywords": sorted({category, *pages}),
                **extra,
            },
        }

    def relate(group, target, relation, evidence):
        edges.append(
            {
                "source": f"{repo}/{group}",
                "target": target,
                "relation": relation,
                "evidence": evidence,
            }
        )

    registered = {}
    for source in declarations.sources.values():
        reference = f"{prefix}_source_{source.id}"
        for name, dataset in source.datasets.items():
            if lake is not None and (
                not (info := lake.info(dataset.id)) or not info.rows
            ):
                continue
            registered[dataset.id] = f"{reference}/{name}"
            category = "measurements"
            if name in {"notices", "events", "flares", "storm_cases"}:
                category = "events"
            elif name in {"forecast", "kp_3h", "outlook", "ephemeris"}:
                category = "models"
            elif dataset.health or name in {"stations", "volcanoes", "regions"}:
                category = "context"
            add(
                reference,
                name,
                dataset.title,
                category,
                dataset.origin or "source",
                f"{source.agency} · {source.title}. {dataset.sampling.get('note', '')}".strip(),
                studies[dataset.id],
                field=dataset.primary,
            )

    for group in sorted(hashes):
        if group not in studies and group != "orbits":
            continue  # excludes private or unrelated operational groups
        if groups is not None and group not in groups:
            raise ValueError(f"Publication is missing {group}")
        category = "measurements"
        title = group.split("/")[-1].replace("_", " ").capitalize()
        notes = f"Published {group} group for the weekly Atlas."
        if page := primary.get(group):
            title, notes = page.title, page.description
        if feed := FEEDS.get(group.removeprefix("observations/")):
            title, notes = feed.title, f"{feed.variable} ({feed.unit}). {feed.rule}"
        if event := events.get(group):
            if groups is not None and event.tag not in groups[group]:
                raise ValueError(f"Missing event tag on {group}")
            category, title = "events", event.name
            notes += f" Select members by {event.tag}."
        elif group in {
            "orbits",
            "solar/forecast",
            "solar/kp_3h",
            "solar/kp_forecast",
            "solar/kp_outlook",
        }:
            category = "models"
        elif group in {"stations", "solar/regions"}:
            category = "context"
        add(repo, group, title, category, "published", notes, studies[group])
        for source in SOURCES.get(group, ()):
            if source in registered:
                relate(
                    group,
                    registered[source],
                    "related",
                    f"The weekly {group} reducer can use {source}.",
                )

    for model in models:
        group = model["group"]
        if group != f"derived/{model['id']}/{model['version']}" or (
            groups is not None and group not in groups
        ):
            raise ValueError(f"Invalid model publication {group}")
        add(
            repo,
            group,
            model["name"],
            "models",
            "derived",
            model["description"],
            model["pages"],
            version=model["version"],
            code_hash=model["code_hash"],
            parameters=json.dumps(model["parameters"], sort_keys=True),
        )
        for alias, source in model["inputs"].items():
            if (
                f"{repo}/{source}" not in assets
                or model["input_hashes"][alias] != hashes[source]
            ):
                raise ValueError(f"Invalid input {alias} for {group}")
            relate(
                group,
                f"{repo}/{source}",
                "derived_from",
                f"Published {model['key']} uses {source} as {alias}.",
            )

    # A newly registered source may not have any data yet. Keep it usable by
    # the collector without representing it as an observed measurement.
    repositories = sorted(
        {repo, *(f"{prefix}_source_{name}" for name in declarations.sources)}
    )
    empty = sorted(
        set(repositories) - {asset["reference"] for asset in assets.values()}
    )
    snapshots = {repo: atlas.snapshot} if atlas is not None else {}
    if lake is not None:
        for name in declarations.sources:
            pin = lake.pins.get(name)
            if not pin:
                # Lake.info returns None both for an initial Icechunk commit
                # without a Zarr root and for a missing registration.
                source = polaris.repository(f"source_{name}")
                if source is None:
                    raise LookupError(
                        f"Initialize the missing source repository {name}"
                    )
                pin = source.lookup_branch("main")
                if source.lookup_snapshot(pin).parent_id is not None:
                    raise ValueError(
                        f"Check the Zarr root of {name} and repeat discovery"
                    )
            snapshots[f"{prefix}_source_{name}"] = pin
    publication = None
    if atlas is not None:
        publication = {
            key: atlas.publication[key] for key in ("published", "end", "live")
        }
    return {
        "prefix": prefix,
        "publication": publication,
        "repositories": repositories,
        "empty_repositories": empty,
        "snapshots": snapshots,
        "assets": assets,
        "relationships": edges,
    }


def inventory(offline):
    """Read using the deployment's data reader, or preview declarations offline."""
    if offline:
        return {"origin": "offline", **describe(None, None, "constellation")}
    if os.environ.get("CONSTELLATION_INSIGHTS_STORAGE") != "polaris":
        raise ValueError("Set CONSTELLATION_INSIGHTS_STORAGE=polaris or use --offline")
    env, _ = huron.resolve(os.environ, "atlas")
    site = {
        "origin": "polaris",
        "realm": env["POLARIS_REALM"],
        "native_catalog": env["CATALOG"],
        "native_namespace": env["NAMESPACE"],
    }
    prefix = env.get("CONSTELLATION_INSIGHTS_PREFIX", "constellation")
    atlas = Atlas()
    if not atlas.publication.get("live"):
        raise ValueError("Select a live Airflow publication")
    lake = Lake(pins=atlas.publication.get("source_snapshots"))
    return {**site, **describe(atlas, lake, prefix)}


def organization_inventory(offline):
    """Describe shared source groups under the spacecraft they cover."""
    from scripts.catalog import layout
    from scripts.catalog.satellites import satellite_assets

    if not offline:
        if (
            os.environ.get("POLARIS_REALM"),
            os.environ.get("CATALOG"),
            os.environ.get("NAMESPACE"),
        ) != (layout.REALM, layout.CATALOG, "products"):
            raise ValueError("Check the datalake reader configuration")
        os.environ["CONSTELLATION_INSIGHTS_WORKLOAD"] = "reader"
        os.environ["CONSTELLATION_INSIGHTS_DISCOVERY_MAP"] = json.dumps(
            {
                k: v
                for k, v in layout.repositories().items()
                if k not in layout.OPERATIONS
            }
        )
    result = inventory(offline)
    result["repository_namespaces"] = layout.repositories()
    result["satellite_assets"] = satellite_assets(result["assets"], layout.satellites())
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--organization", action="store_true")
    args = parser.parse_args()
    describe_site = organization_inventory if args.organization else inventory
    print(json.dumps(describe_site(args.offline), indent=2))
