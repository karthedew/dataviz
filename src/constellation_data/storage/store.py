"""Ingest demonstration cuts together, then query immutable Icechunk snapshots."""

import fcntl
import hashlib
import json
import os
import re
from collections.abc import Iterable, Iterator
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime, timedelta
from functools import cached_property
from pathlib import Path
from urllib.parse import urlsplit

import icechunk as ic
import numpy as np
import xarray as xr
import zarr

from constellation_insights.config.catalog import (
    OBSERVATIONS,
    PAGES,
    ROOT,
    STUDIES,
    _fields,
    _text,
)
from constellation_insights.config.registry import (
    Registry,
    apply_registry,
    load_registry,
)
from constellation_insights.science import solar

from ..publishing.products import ALGORITHMS, load_algorithms, materialize
from . import polaris, reads
from .mode import published
from .samples import ground, observations, orbits, storm_observations, volcano_reports
from .samples import utc as _utc

SAMPLES = ROOT / "data"


def _path() -> Path:
    return Path(
        os.environ.get("CONSTELLATION_INSIGHTS_STORE", ROOT / ".local/atlas")
    ).resolve()


@contextmanager
def writing(path: Path) -> Iterator[None]:
    """One process at a time may commit to a local repository."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(path.name + ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def repository(path: Path | None = None, *, write=False) -> ic.Repository:
    if path is None and polaris.enabled():
        repo = polaris.repository("atlas", create=write)
        if repo is None:
            raise LookupError("No Polaris atlas yet. Run the publication DAG first.")
        return repo
    path = path or _path()
    path.mkdir(parents=True, exist_ok=True)
    return ic.Repository.open_or_create(
        ic.local_filesystem_storage(str(path.resolve()))
    )


def _operations(doc: dict, payloads: dict[str, bytes]) -> xr.Dataset:
    """Validate read-only engineering history against this publication's bodies."""
    inventory = json.loads(payloads["stations"])
    sensors = {
        sat["id"]: set(sat.get("instruments", []))
        for sat in json.loads(payloads["orbits"])["satellites"]
    }
    for group in inventory["systems"]:
        source = group["source"]
        if source == "stations":
            ids = {r["id"] for r in inventory["stations"]}
        else:
            ids = {
                r.get("body", r["label"])
                for r in json.loads(payloads[source])["records"]
            }
        if conflict := sensors.keys() & ids:
            raise ValueError(f"Ambiguous body IDs {sorted(conflict)}")
        for key in ids:
            sensors[key] = {i["code"] for i in group["instruments"]}
    _fields(doc, {"source_url", "records"})
    url = _text(doc.get("source_url"), "source_url")
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or any(c.isspace() for c in url)
    ):
        raise ValueError(
            "Expected an HTTPS source without credentials for operational data"
        )
    records = doc.get("records")
    if not isinstance(records, list) or not records:
        raise ValueError("Expected operational records")
    fields = ("body", "instrument", "metric", "unit", "register", "text")
    seen = set()
    for row in records:
        _fields(row, {"time", "value", *fields})
        body = _text(row.get("body"), "body")
        if body not in sensors:
            raise ValueError(f"Unknown operational body {body!r}")
        if "instrument" in row:
            code = _text(row["instrument"], "instrument")
            if code not in sensors[body]:
                raise ValueError(f"Unknown instrument {code!r} for {body}")
        elif "register" in row:
            raise ValueError("Register readback requires an instrument")
        if "register" in row:
            _text(row["register"], "register")
        # A word such as "Operational" has no unit, so only a number needs one.
        worded = "text" in row
        if worded == ("value" in row):
            raise ValueError("An operational record needs either a value or a text")
        for key in ("metric", "time", "text" if worded else "unit"):
            _text(row.get(key), key)
        row["time"] = _utc(row["time"])
        if not worded and (
            type(row["value"]) not in (int, float) or not np.isfinite(row["value"])
        ):
            raise ValueError("Operational values must be finite numbers")
        identity = (
            body,
            row.get("instrument"),
            row["metric"],
            row.get("register"),
            row["time"],
        )
        if identity in seen:
            raise ValueError("Duplicate operational record")
        seen.add(identity)
    words = {
        field: np.array([r.get(field, "") for r in records], dtype="T")
        for field in fields
    }
    return xr.Dataset(
        data_vars={
            "value": ("obs", [float(r.get("value", np.nan)) for r in records]),
            "text": ("obs", words.pop("text")),
        },
        coords={
            "time": (
                "obs",
                np.array([r["time"] for r in records], dtype="datetime64[us]"),
            ),
            **{field: ("obs", values) for field, values in words.items()},
        },
        attrs={"source_url": doc["source_url"]},
    ).sortby("time")


def primary_observations() -> set[str]:
    """Feeds a notebook cannot open without. Supplemental ones may be missing."""
    return {
        study.sources[0].removeprefix("observations/") for study in STUDIES.values()
    }


def ingest(
    repo: ic.Repository,
    source: Path = SAMPLES,
    *,
    registry: dict | None = None,
    algorithms: Path = ALGORITHMS,
    branch: str = "main",
    live: bool = False,
    source_snapshots: dict[str, str] | None = None,
) -> str:
    """Publish only complete batches. Identical inputs reuse the current version."""
    files = {"orbits": source / "orbits.json", "stations": source / "stations.json"}
    needed = primary_observations()
    for key in OBSERVATIONS:
        file = source / "samples" / f"{key}.json"
        if key in needed or file.exists():
            files[f"observations/{key}"] = file
    if (source / "operations.json").is_file():
        files["operations"] = source / "operations.json"
    if (source / "storms.json").exists():
        files["storms"] = source / "storms.json"
    if (source / "volcanoes.json").exists():
        files["volcanology/reports"] = source / "volcanoes.json"
    payloads = {key: file.read_bytes() for key, file in files.items()}
    if registry is not None:
        orbits_doc = apply_registry(json.loads(payloads["orbits"]), registry)
        payloads["orbits"] = (
            json.dumps(orbits_doc, separators=(",", ":"), allow_nan=False) + "\n"
        ).encode()
    # Store ground definitions with their published inventory, so an edit to a
    # constellation never changes the meaning of an older snapshot.
    systems = (
        registry.ground if isinstance(registry, Registry) else load_registry().ground
    )
    inventory = json.loads(payloads["stations"])
    inventory["systems"] = systems
    payloads["stations"] = json.dumps(inventory, sort_keys=True).encode()
    regional = source / "volcano_events.json"
    if regional.exists():
        doc = json.loads(regional.read_bytes())
        for key in ("fire", "earthquake"):
            if key in doc and doc[key]["records"]:
                layer = {**doc[key], "start": doc["start"], "end": doc["end"]}
                payloads[f"volcanology/{key}"] = json.dumps(layer).encode()
    solar_file = source / "solar_events.json"
    if solar_file.exists():
        solar_doc = json.loads(solar_file.read_bytes())
        if (source / "kp.json").exists():
            solar_doc["geomagnetic"] = json.loads((source / "kp.json").read_bytes())
        payloads.update(solar.payloads(solar_doc))
    # Recheck even unchanged telemetry when an instrument or inventory changes.
    operational_data = (
        _operations(json.loads(payloads["operations"]), payloads)
        if "operations" in payloads
        else None
    )
    hashes = {key: hashlib.sha256(buf).hexdigest() for key, buf in payloads.items()}
    session = repo.writable_session(branch)
    group = zarr.open_group(session.store, mode="a", zarr_format=3)
    previous = group.attrs.get("inputs", {})
    optional = {
        *solar.GROUPS,
        "operations",
        "storms",
        "volcanology/reports",
        "volcanology/fire",
        "volcanology/earthquake",
    }
    # Unregistered feeds should only remain accessible on older snapshots.
    optional.update(key for key in previous if key.startswith("observations/"))
    for missing in optional.intersection(previous) - payloads.keys():
        del group[missing]
    converters = {
        "orbits": orbits,
        "stations": ground,
        "storms": storm_observations,
        "volcanology/reports": volcano_reports,
    }
    for name, buf in payloads.items():
        if previous.get(name) == hashes[name]:
            continue
        if name == "operations":
            ds = operational_data
        else:
            doc = json.loads(buf)
            ds = (
                solar.dataset(name, doc)
                if name in solar.GROUPS
                else converters.get(name, observations)(doc)
            )
        if name in {"volcanology/fire", "volcanology/earthquake"}:
            start, end = _utc(doc["start"]), _utc(doc["end"])
            if (
                "lat" not in ds
                or ds.time.values[0] < np.datetime64(start)
                or ds.time.values[-1] > np.datetime64(end)
            ):
                raise ValueError("Invalid regional volcano observations")
            ds.attrs.update(start=doc["start"], end=doc["end"])
        ds.to_zarr(
            session.store, group=name, mode="w", consolidated=False, zarr_format=3
        )
    if previous != hashes:
        group.attrs["inputs"] = hashes
    changed = materialize(session, hashes, load_algorithms(algorithms))
    start = datetime.fromisoformat(json.loads(payloads["orbits"])["start"])
    end = (start + timedelta(days=7)).astimezone(UTC).isoformat()
    publication = {"end": end, "live": live}
    if source_snapshots is not None:
        publication["source_snapshots"] = source_snapshots
    if (
        previous == hashes
        and not changed
        and group.attrs.get("publication") == publication
    ):
        return session.snapshot_id
    # materialize() updated the root product manifest via another Zarr handle.
    zarr.open_group(session.store, mode="a").attrs["publication"] = publication
    return session.commit(
        "Publish observations, tracks and derived products", {"week_end": end}
    )


def weeks(repo: ic.Repository) -> dict[str, str]:
    """UTC cutoff -> newest publication for each retained seven-day replay."""
    result = {}
    for snap in repo.ancestry(branch="main"):
        if end := snap.metadata.get("week_end"):
            result.setdefault(end, snap.id)
    for name in repo.list_tags():
        if re.fullmatch(r"atlas-day-\d{4}-\d\d-\d\d", name):
            result.setdefault(name[10:] + "T00:00:00+00:00", repo.lookup_tag(name))
    for name in repo.list_branches():
        if re.fullmatch(r"week-\d{4}-\d\d-\d\dT\d\dZ", name):
            result[name[5:-1] + ":00:00+00:00"] = repo.lookup_branch(name)
    return dict(sorted(result.items(), reverse=True))


class Atlas:
    """Pin one consistent snapshot across notebook cells and joins."""

    period = None

    def __init__(
        self,
        repo: ic.Repository | None = None,
        snapshot: str | None = None,
        *,
        workers: int | None = None,
    ):
        self.workers = reads.workers(workers)
        self._cache: dict[str, xr.Dataset] = {}
        shared = repo is None
        repo = repo or repository()
        snapshot = snapshot or os.environ.get("CONSTELLATION_INSIGHTS_SNAPSHOT")
        if not snapshot:
            snapshot = repo.lookup_branch("main")
            if repo.lookup_snapshot(snapshot).parent_id is None:
                if polaris.enabled():
                    raise LookupError(
                        "Empty Polaris atlas. Run the publication DAG first."
                    )
                if published():
                    raise LookupError(
                        "Nothing is published on this computer yet. Run "
                        "constellation-insights pipeline run first."
                    )
                # The first publication may be under way. It has better data.
                with writing(_path()) if shared else nullcontext():
                    snapshot = repo.lookup_branch("main")
                    if repo.lookup_snapshot(snapshot).parent_id is None:
                        snapshot = ingest(repo)
        self.repo = repo
        self.snapshot = snapshot
        self.session = repo.readonly_session(snapshot_id=snapshot)

    @cached_property
    def _root(self):
        return zarr.open_group(self.session.store, mode="r", use_consolidated=False)

    @cached_property
    def publication(self):
        info = self.repo.lookup_snapshot(self.snapshot)
        start = datetime.fromisoformat(self._root["orbits"].attrs["start"])
        return {
            "published": info.written_at.isoformat(),
            "end": (start + timedelta(days=7)).isoformat(),
            **self._root.attrs.get("publication", {}),
        }

    def prefetch(self, groups: Iterable[str]) -> None:
        """Materialize each small published group once per immutable snapshot."""
        missing = [g for g in dict.fromkeys(groups) if g not in self._cache]
        if missing:
            self._cache.update(
                reads.load_groups(self.session.store, missing, self.workers)
            )

    def read_many(self, groups: Iterable[str]) -> dict[str, xr.Dataset]:
        """Read independent xarray groups concurrently, retaining their native axes."""
        names = list(dict.fromkeys(groups))
        self.prefetch(names)
        return {group: self.read(group) for group in names}

    def read(self, group: str) -> xr.Dataset:
        self.prefetch([group])
        # A cell can edit its own arrays and attributes without corrupting
        # other pages that share this reader.
        ds = self._cache[group].copy(deep=True)
        if "obs" in ds.dims and "body" not in ds.coords:
            if "platform" in ds.coords:
                ids = [self._platform_ids.get(p, "") for p in ds.platform.values]
                ds = ds.assign_coords(body=("obs", np.asarray(ids, dtype="T")))
            elif group.startswith("observations/"):
                style = STUDIES.get(group.split("/")[1])
                if style and style.mode == "stations":
                    ds = ds.assign_coords(body=ds.label)
        return ds

    @cached_property
    def _platform_ids(self) -> dict[str, str]:
        return {
            label: s["id"]
            for s in self._root["orbits"].attrs["catalog"]
            for label in (s["name"], s["id"], *s.get("aliases", []))
        }

    def bodies(self, slug: str | None = None) -> list[dict]:
        """Discover bodies with relevant sensors, independent of event attribution."""
        from ..domain import bodies

        catalog = bodies(self)
        if slug is None:
            return catalog
        codes = set(PAGES[slug].instruments)
        if not codes:
            return [body for body in catalog if slug in body["phenomena"]]
        return [
            body
            for body in catalog
            if any(
                codes.intersection((sensor["code"], *sensor.get("aliases", [])))
                for sensor in body["instruments"]
            )
        ]

    def sources(self, slug: str) -> dict[str, xr.Dataset]:
        """Read each declared input on its own native axes."""
        return self.read_many(g for g in PAGES[slug].sources if g in self._root)

    def event(self, slug: str, event: str, key: str) -> xr.Dataset:
        """Select a tagged event from the named phenomenology."""
        spec = next((e for e in PAGES[slug].events if e.name == event), None)
        if spec is None:
            raise KeyError(f"Unknown event {event!r} in {slug}")
        data = self.read(spec.group)
        tags = data[spec.tag]
        return data.isel({tags.dims[0]: tags == key})

    def operations(self) -> xr.Dataset | None:
        return self._optional("operations")

    def health(self, body: str) -> xr.Dataset | None:
        return self._operational_history(body, "")

    def calibration(self, body: str, instrument: str) -> xr.Dataset | None:
        if not instrument:
            raise ValueError("Select an instrument")
        return self._operational_history(body, instrument)

    def _operational_history(self, body: str, instrument: str) -> xr.Dataset | None:
        ds = self.operations()
        if ds is None:
            return None
        return ds.isel(obs=(ds.body == body) & (ds.instrument == instrument))

    def products(self, page: str | None = None) -> list[dict]:
        """Discover the products actually published in this snapshot."""
        return [
            p
            for p in self._root.attrs.get("products", [])
            if page is None or page in p["pages"]
        ]

    def derived(self, name: str, *, version: str | None = None) -> xr.Dataset:
        """Read by id, id@version or explicit version. Default to the highest published version."""
        if "@" in name:
            if version is not None:
                raise ValueError("Provide the version only once")
            name, version = name.split("@", 1)
        matches = [
            p
            for p in self.products()
            if p["id"] == name and (version is None or p["version"] == version)
        ]
        if not matches:
            raise KeyError(
                f"No published product {name} {version or ''} in snapshot {self.snapshot}"
            )
        selected = max(matches, key=lambda p: tuple(map(int, p["version"].split("."))))
        return self.read(selected["group"])

    def product_observations(self, key: str) -> xr.Dataset:
        """Expose derived values on the observation axis used by analysis and replay."""
        ds = self.derived(key)
        if ds.attrs["product"]["kind"] == "storms":
            return ds
        ds = (
            ds.drop_indexes("time")
            .rename_dims({"time": "obs"})
            .rename_vars({"count": "input_count"})
        )
        return ds.assign(
            label=("obs", np.full(ds.sizes["obs"], ds.attrs["title"], dtype="T"))
        )

    def study(self, slug: str) -> xr.Dataset:
        return self.read(f"observations/{slug}")

    def storms(self) -> xr.Dataset | None:
        """Read the optional storm cases, including from older snapshots."""
        return self._optional("storms")

    def solar(self) -> dict[str, xr.Dataset] | None:
        """Return the solar catalog with its dated region reports and issued forecasts."""
        if "solar/flares" not in self._root:
            return None
        data = self.read_many(g for g in solar.GROUPS if g in self._root)
        return {name.split("/")[1]: ds for name, ds in data.items()}

    def solar_wind(self) -> dict[str, xr.Dataset]:
        """The active spacecraft's speed and GSM Bz feeds can have different gaps."""
        groups = ("observations/solar_wind", "observations/imf_bz")
        data = self.read_many(g for g in groups if g in self._root)
        return {name.split("/")[1]: ds for name, ds in data.items()}

    def volcano_reports(self) -> xr.Dataset | None:
        return self._optional("volcanology/reports")

    def _optional(self, group: str) -> xr.Dataset | None:
        try:
            return self.read(group)
        except zarr.errors.GroupNotFoundError:
            return None

    def volcano_observations(self, slug: str) -> xr.Dataset:
        """Use regional detail only when it covers the shared replay window."""
        if slug not in {"fire", "earthquake"}:
            raise ValueError("Expected a thermal or earthquake dataset")
        detail = self._optional(f"volcanology/{slug}")
        if detail is not None:
            times = self.read("orbits").time.values
            if (
                np.datetime64(_utc(detail.attrs["start"])) <= times[0]
                and np.datetime64(_utc(detail.attrs["end"])) >= times[-1]
            ):
                return detail
        return self.study(slug)

    def link_orbits(self, ds: xr.Dataset) -> xr.Dataset:
        """Match platform and time to the replay. Never extrapolate outside its window."""
        if "platform" not in ds.coords:
            return ds
        tracks = self.read("orbits")
        names = [
            name
            for s in tracks.attrs["catalog"]
            for name in (s["name"], s["id"], *s.get("aliases", []))
        ]
        times = tracks.time.values
        inside = (ds.time >= times[0]) & (ds.time <= times[-1])
        return ds.assign_coords(replayable=inside & ds.platform.isin(names))

    def daily_counts(self, studies: Iterable[str] = STUDIES) -> xr.Dataset:
        """Outer-align sampled row counts by UTC day. Missing coverage stays missing."""
        studies = list(studies)
        self.prefetch(f"observations/{slug}" for slug in studies)
        counts = []
        for slug in studies:
            days, n = np.unique(
                self.study(slug).time.values.astype("datetime64[D]"), return_counts=True
            )
            counts.append(xr.DataArray(n, dims="day", coords={"day": days}, name=slug))
        return xr.merge(counts, join="outer", compat="no_conflicts")
