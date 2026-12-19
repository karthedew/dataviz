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

from . import polaris, reads, solar
from .catalog import OBSERVATIONS, PAGES, ROOT, STUDIES, _fields, _text
from .products import ALGORITHMS, load_algorithms, materialize
from .registry import Registry, apply_registry, load_registry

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


def _utc(value: str) -> datetime:
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("Observation times must include a UTC offset")
    return stamp.astimezone(UTC).replace(tzinfo=None)


def _check_coords(lat, lon):
    if not (np.all(np.abs(lat) <= 90) and np.all(np.abs(lon) <= 180)):
        raise ValueError("Invalid latitude or longitude")


def observations(doc: dict) -> xr.Dataset:
    rows = doc["records"]
    if not rows:
        raise ValueError("No observations")
    values = np.array([r["value"] for r in rows], dtype=float)
    if not np.isfinite(values).all():
        raise ValueError("Non-finite observation")
    ds = xr.Dataset(
        data_vars={
            "value": (
                "obs",
                values,
                {"units": doc["unit"], "long_name": doc["variable"]},
            ),
            "label": ("obs", np.array([r["label"] for r in rows], dtype="T")),
        },
        coords={
            "time": (
                "obs",
                np.array([_utc(r["time"]) for r in rows], dtype="datetime64[us]"),
            )
        },
        attrs={
            k: doc[k]
            for k in (
                "title",
                "agency",
                "source_url",
                "description",
                "variable",
                "unit",
            )
        },
    )
    for field in ("platform", "storm", "event", "body", "instrument"):
        if any(field in r for r in rows):
            labels = np.array([r.get(field) or "" for r in rows], dtype="T")
            ds = ds.assign_coords({field: ("obs", labels)})
    # Keep optional USGS fields aligned with each event through the time sort.
    if any("url" in r for r in rows):
        urls = [r.get("url") or "" for r in rows]
        if any(url and not url.startswith("https://") for url in urls):
            raise ValueError("Expected HTTPS observation URLs")
        ds["url"] = ("obs", np.array(urls, dtype="T"))
    if all(r.get("depth_km") is not None for r in rows):
        depths = np.array([r["depth_km"] for r in rows], dtype=float)
        if not np.isfinite(depths).all():
            raise ValueError("Non-finite earthquake depth")
        ds["depth_km"] = ("obs", depths, {"units": "km", "positive": "down"})
    if any(r["lat"] is not None or r["lon"] is not None for r in rows):
        lat, lon = (np.array([r[k] for r in rows], dtype=float) for k in ("lat", "lon"))
        _check_coords(lat, lon)
        ds = ds.assign_coords(
            lat=("obs", lat, {"units": "degrees_north"}),
            lon=("obs", lon, {"units": "degrees_east"}),
        )
    return ds.sortby("time")


def storm_observations(doc: dict) -> xr.Dataset:
    """Keep case metadata and individual flash coordinates in one group."""
    catalog = doc.get("storms")
    if not isinstance(catalog, list) or not catalog:
        raise ValueError("Missing storm catalog")
    windows = {}
    for item in catalog:
        if not isinstance(item, dict):
            raise TypeError("Invalid storm catalog entry")
        key = item.get("id")
        if not isinstance(key, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_-]*", key
        ):
            raise ValueError("Invalid storm ID")
        if key in windows:
            raise ValueError(f"Duplicate storm ID: {key}")
        if not isinstance(item.get("title"), str) or not item["title"].strip():
            raise ValueError(f"Missing title for storm {key}")
        center = item.get("center")
        if (
            not isinstance(center, list)
            or len(center) != 2
            or not all(type(x) in (float, int) for x in center)
        ):
            raise ValueError(f"Invalid center for storm {key}")
        _check_coords(*center)
        start, end = _utc(item["start"]), _utc(item["end"])
        if start >= end:
            raise ValueError(f"Invalid time range for storm {key}")
        windows[key] = start, end

    seen = set()
    for row in doc["records"]:
        key = row.get("storm")
        if not isinstance(key, str) or key not in windows:
            raise ValueError(f"Unknown storm ID: {key}")
        start, end = windows[key]
        if not start <= _utc(row["time"]) < end:
            raise ValueError(f"Observation outside time range for storm {key}")
        seen.add(key)
    if missing := windows.keys() - seen:
        raise ValueError(f"No observations for storms: {sorted(missing)}")
    ds = observations(doc)
    if "lat" not in ds.coords:
        raise ValueError("Storm observations require latitude and longitude")
    ds.attrs["storms"] = catalog
    return ds


def volcano_reports(doc: dict) -> xr.Dataset:
    """Keep the summit inventory and USGS publication times in the same snapshot."""
    start, end = _utc(doc["start"]), _utc(doc["end"])
    if start >= end or not doc["volcanoes"]:
        raise ValueError("Invalid volcano catalog or time range")
    ids = set()
    for site in doc["volcanoes"]:
        key = site["id"]
        if key in ids or not re.fullmatch(r"[a-z0-9_-]+", key) or not site["name"]:
            raise ValueError("Invalid or duplicate volcano ID")
        _check_coords(site["lat"], site["lon"])
        ids.add(key)
    reports = doc["reports"]
    times = [_utc(r["time"]) for r in reports]
    seen = set()
    for report, time in zip(reports, times, strict=True):
        key = (report["volcano"], report["url"])
        if report["volcano"] not in ids or not start <= time <= end:
            raise ValueError("Unknown volcano or report outside publication window")
        if key in seen or not report["url"].startswith("https://"):
            raise ValueError("Duplicate or invalid volcano notice URL")
        seen.add(key)
    return xr.Dataset(
        data_vars={
            field: (
                "report",
                np.asarray([r.get(field, "") for r in reports], dtype="T"),
            )
            for field in ("title", "summary", "url", "type", "notice_id", "scope")
        },
        coords={
            "time": ("report", np.array(times, dtype="datetime64[us]")),
            "volcano": ("report", np.array([r["volcano"] for r in reports], dtype="T")),
        },
        attrs={k: v for k, v in doc.items() if k != "reports"},
    ).sortby("time")


def orbits(doc: dict) -> xr.Dataset:
    satellites = doc["satellites"]
    ids = [s["id"] for s in satellites]
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate satellite ID")
    tracks = np.asarray([s["positions"] for s in satellites], dtype=float)
    if (
        tracks.shape[-1] != 3
        or not np.isfinite(tracks).all()
        or (tracks[:, :, 2] < 0).any()
    ):
        raise ValueError("Invalid orbit positions")
    _check_coords(tracks[:, :, 1], tracks[:, :, 0])
    step = doc["step_seconds"]
    if step <= 0 or (tracks.shape[1] - 1) * step != 7 * 86400:
        raise ValueError("Expected a complete seven-day orbit window")
    times = np.datetime64(_utc(doc["start"])) + np.arange(
        tracks.shape[1]
    ) * np.timedelta64(step, "s")
    dims = ("satellite", "time")
    ds = xr.Dataset(
        data_vars={
            "lon": (dims, tracks[:, :, 0], {"units": "degrees_east"}),
            "lat": (dims, tracks[:, :, 1], {"units": "degrees_north"}),
            "alt": (dims, tracks[:, :, 2], {"units": "km"}),
        },
        coords={"satellite": np.asarray(ids, dtype="T"), "time": times},
        attrs={k: v for k, v in doc.items() if k != "satellites"},
    )
    ds.attrs["catalog"] = [
        {k: v for k, v in s.items() if k != "positions"} for s in satellites
    ]
    for v in ds.data_vars:
        # Overview reads all tracks together. Keep the whole (~260 KiB) week
        # per field together, rather than making 70 tiny S3 requests per field.
        ds[v].encoding["chunks"] = ds[v].shape
    return ds


def ground(doc: dict) -> xr.Dataset:
    rows = doc["stations"]
    lat, lon = (np.array([r[k] for r in rows], dtype=float) for k in ("lat", "lon"))
    _check_coords(lat, lon)
    return xr.Dataset(
        data_vars={"name": ("station", np.array([r["name"] for r in rows], dtype="T"))},
        coords={
            "station": np.array([r["id"] for r in rows], dtype="T"),
            "lat": ("station", lat),
            "lon": ("station", lon),
        },
        attrs={k: v for k, v in doc.items() if k != "stations"},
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
    if previous == hashes and not changed:
        return session.snapshot_id
    start = datetime.fromisoformat(json.loads(payloads["orbits"])["start"])
    end = (start + timedelta(days=7)).astimezone(UTC).isoformat()
    # materialize() updated the root product manifest via another Zarr handle.
    zarr.open_group(session.store, mode="a").attrs["publication"] = {
        "end": end,
        "live": live,
    }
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
        from .domain import bodies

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
