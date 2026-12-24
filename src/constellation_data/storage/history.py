"""Read a bounded UTC interval from the rolling, immutable atlas publications."""

from datetime import UTC, datetime, timedelta

import numpy as np
import xarray as xr

from constellation_insights.science import solar

from ..publishing import aggregations
from .store import Atlas, weeks

WEEK = timedelta(days=7)
MAX_SPAN = timedelta(days=30)


def utc(value: str) -> datetime:
    stamp = datetime.fromisoformat(value)
    return stamp.astimezone(UTC) if stamp.tzinfo else stamp.replace(tzinfo=UTC)


def _ms(stamp):
    return round(stamp.timestamp() * 1000)


def _align_observations(pieces):
    # Older imports and regional feeds can lack the optional sensor tags from
    # the live feed. Preserve known tags without attributing the others to it.
    for field in ("platform", "body", "instrument"):
        if any(field in ds.coords for ds in pieces):
            for ds in pieces:
                if field not in ds.coords:
                    ds.coords[field] = ("obs", np.full(ds.sizes["obs"], "", dtype="T"))


def publications(atlas: Atlas, *, pinned=False):
    # Old sample snapshots predate the week_end commit metadata.
    saved = {} if pinned else weeks(atlas.repo)
    return {**saved, atlas.publication["end"]: atlas.snapshot}


def slices(available, start, end):
    """Cover [start, end) backwards. Use the nearest cut covering the right
    edge, then skip every overlapping hour already accounted for. Preserve gaps.
    """
    if not timedelta(minutes=1) <= end - start <= MAX_SPAN:
        raise ValueError("Choose a range between one minute and 30 days.")
    cuts = sorted((utc(key), snapshot) for key, snapshot in available.items())
    if not cuts or end > cuts[-1][0]:
        raise ValueError("The end must not exceed the latest publication.")
    result = []
    cursor = end
    while cursor > start:
        covering = next((c for c in cuts if cursor <= c[0] < cursor + WEEK), None)
        if covering is None:
            covering = next((c for c in reversed(cuts) if c[0] < cursor), None)
            if covering is None or covering[0] <= start:
                break
        cutoff, snapshot = covering
        left = max(start, cutoff - WEEK)
        result.append((left, min(cursor, cutoff), snapshot))
        cursor = left
    if not result:
        raise ValueError("No retained publication overlaps this range.")
    return list(reversed(result))


class RangeAtlas(Atlas):
    """A read-only notebook view. Static metadata and versions come from the
    final publication. Observations keep their native axes and UTC timestamps.
    """

    def __init__(self, repo, available, start, end):
        parts = slices(available, start, end)
        super().__init__(repo, snapshot=parts[-1][2])
        self.start, self.end = start, end
        self.parts = [(a, b, Atlas(repo, snapshot=s)) for a, b, s in parts]
        # The final publication also supplies metadata and the prefetched groups.
        self.parts[-1][2]._cache = self._cache
        self.period = {
            "start": _ms(start),
            "end": _ms(end),
            "partial": sum((b - a for a, b, _ in parts), timedelta()) < end - start,
            "coverage": [
                {"start": _ms(a), "end": _ms(b), "snapshot": s} for a, b, s in parts
            ],
        }
        self._selected = {}

    def read(self, group):
        if group not in self._selected:
            self._selected[group] = self._select(group)
        return self._selected[group].copy(deep=True)

    def _select(self, group):
        if group == "orbits":
            return self._orbits()
        if group.startswith("derived/"):
            product = next(p for p in self.products() if p["group"] == group)
            # Immutable publications retain the entrypoint recorded before the
            # package migrations. All identifiers mean the same built-in bins.
            if product["entrypoint"] in {
                "dataviz.aggregations:compute",
                "constellation_insights.aggregations:compute",
                "constellation_insights.publishing.aggregations:compute",
                "constellation_data.publishing.aggregations:compute",
            }:
                return self._series(product)
        elif not group.startswith(("observations/", "volcanology/")) and group not in {
            "storms",
            "solar/flares",
            "solar/regions",
            "solar/kp",
            "operations",
        }:
            return super().read(group)

        axis = "peak" if group == "solar/flares" else "time"
        pieces = []
        coverage = []
        for left, right, atlas in self.parts:
            if group not in atlas._root:
                continue
            ds = atlas.read(group)
            if group in ("solar/flares", "volcanology/reports"):
                begin = max(left, utc(ds.attrs["start"]))
                stop = min(right, utc(ds.attrs["end"]))
                if begin < stop:
                    coverage.append([_ms(begin), _ms(stop)])
            t = ds[axis]
            lo = np.datetime64(left.replace(tzinfo=None))
            hi = np.datetime64(right.replace(tzinfo=None))
            keep = (t >= lo) & (t < hi)
            if group == "solar/kp":
                cutoff = np.datetime64(self.end.replace(tzinfo=None))
                keep &= t + np.timedelta64(3, "h") <= cutoff
            pieces.append(ds.isel({t.dims[0]: keep}))
        if not pieces:
            return super().read(group)  # retain the normal optional-group error
        dim = pieces[-1][axis].dims[0]
        if dim == "obs":
            _align_observations(pieces)
        if group == "operations":
            for piece in pieces:
                if "text" not in piece:
                    piece["text"] = ("obs", np.full(piece.sizes["obs"], "", dtype="T"))
        if group == "volcanology/reports":
            # Older snapshots omitted both status fields. An explicit empty
            # string keeps their values unknown when joining string arrays.
            for piece in pieces:
                for field in ("alert", "color"):
                    if field not in piece:
                        piece[field] = (
                            "report",
                            np.full(piece.sizes["report"], "", dtype="T"),
                        )
        data = xr.concat(pieces, dim=dim, combine_attrs="override").sortby(axis)
        data.attrs = dict(pieces[-1].attrs)
        if group in ("solar/flares", "solar/regions", "volcanology/reports"):
            data.attrs.update(start=self.start.isoformat(), end=self.end.isoformat())
        if group in ("solar/flares", "volcanology/reports"):
            data.attrs["coverage"] = coverage
        if group == "volcanology/reports":
            sites = {s["id"]: s for d in pieces for s in d.attrs["volcanoes"]}
            data.attrs["volcanoes"] = list(sites.values())
        if "storms" in data.attrs:
            ids = set(data.storm.values.tolist())
            cases = {
                s["id"]: s for d in pieces for s in d.attrs["storms"] if s["id"] in ids
            }
            data.attrs["storms"] = [
                dict(
                    case,
                    start=max(self.start, utc(case["start"])).isoformat(),
                    end=min(self.end, utc(case["end"])).isoformat(),
                )
                for case in cases.values()
            ]
        return data

    def _orbits(self):
        """Bracket arbitrary UTC bounds so the globe can interpolate at both edges."""
        pieces = []
        for i, (left, right, atlas) in enumerate(self.parts):
            ds = atlas.read("orbits")
            times = ds.time.values
            lo = np.datetime64(left.replace(tzinfo=None))
            hi = np.datetime64(right.replace(tzinfo=None))
            first = times.searchsorted(lo, side="right") - 1
            # At a join the next publication owns the shared position. At a
            # gap keep the last point, but never interpolate across the gap.
            joined = i + 1 < len(self.parts) and self.parts[i + 1][0] == right
            stop = times.searchsorted(hi) + (not joined)
            pieces.append(ds.isel(time=slice(max(0, first), stop)))
        tracks = xr.concat(pieces, dim="time", join="inner", combine_attrs="override")
        tracks.attrs = dict(pieces[-1].attrs)
        tracks.attrs["start"] = np.datetime_as_string(
            tracks.time.values[0], unit="s", timezone="UTC"
        )
        ids = set(tracks.satellite.values)
        tracks.attrs["catalog"] = [s for s in tracks.attrs["catalog"] if s["id"] in ids]
        return tracks

    def _series(self, product):
        # Re-bin the selected records rather than including a weekly aggregate
        # that straddles a selection edge or stitching misaligned weekly bins.
        params = product["parameters"]
        width = timedelta(hours=params["hours"])
        bins, remainder = divmod(self.end - self.start, width)
        stop = self.start + (bins + bool(remainder)) * width
        clock = xr.Dataset(
            coords={
                "time": np.array(
                    [self.start.replace(tzinfo=None), stop.replace(tzinfo=None)],
                    dtype="datetime64[us]",
                )
            }
        )
        rows = self.read(product["inputs"]["observations"])
        # The dates in the picker are inclusive on the left, exclusive on the
        # right. Keep observations exactly at the chosen start in the first bin.
        result = aggregations.compute(
            {"observations": rows, "clock": clock}, {**params, "closed": "left"}
        )
        result.attrs.update(super().read(product["group"]).attrs)
        return result

    def storms(self):
        data = super().storms()
        return data if data is not None and data.sizes["obs"] else None

    def _has(self, group):
        # Optional feeds may be absent from the most recent publication.
        return any(group in atlas._root for _, _, atlas in reversed(self.parts))

    def operations(self):
        if not self._has("operations"):
            return None
        return self.read("operations")

    def volcano_observations(self, slug):
        # Each publication decides whether its detailed regional layer covers
        # its own clock; a regional layer may not exist on legacy publications.
        pieces = []
        for left, right, atlas in self.parts:
            ds = atlas.volcano_observations(slug)
            t = ds.time.values.astype("datetime64[ms]").astype("int64")
            pieces.append(ds.isel(obs=(t >= _ms(left)) & (t < _ms(right))))
        _align_observations(pieces)
        return xr.concat(pieces, dim="obs").sortby("time")

    def solar_wind(self):
        if len(self.parts) == 1:
            return super().solar_wind()
        return {
            name: self.read(f"observations/{name}")
            for name in ("solar_wind", "imf_bz")
            if self._has(f"observations/{name}")
        }

    def solar(self):
        data = super().solar()
        if not data:
            if not self._has("solar/flares"):
                return None
            # Keep previously observed events without carrying an older
            # publication's forecast forward past its cutoff.
            data = {
                "flares": self.read("solar/flares"),
                "regions": self.read("solar/regions"),
                "forecast": solar.dataset("solar/forecast", {"rows": []}),
            }
        if "kp" not in data and self._has("solar/kp"):
            data["kp"] = self.read("solar/kp")
        # Forecasts are as-issued products, not observations. Do not show a
        # bulletin from after a historical cutoff as if it were known then.
        forecast = data["forecast"]
        for issue, fields in (
            ("issued", ("c", "m", "x", "proton")),
            ("kp_issued", ("kp",)),
        ):
            stamp = forecast.attrs.get(issue)
            if stamp and utc(stamp) > self.end:
                forecast.attrs[issue] = None
                for field in fields:
                    forecast[field] = xr.full_like(forecast[field], np.nan)
        if "kp" in data:
            data["kp"].attrs["end"] = self.end.isoformat()
            data["kp"].attrs["start"] = self.start.isoformat()
        return data
