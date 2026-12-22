"""Describe and read configured regional and monthly MBTiles imagery."""

import os
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from functools import cache
from html import escape
from pathlib import Path

_MIME = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
}
_REGION = "CONSTELLATION_INSIGHTS_MBTILES"
_MONTHS = "CONSTELLATION_INSIGHTS_BLUE_MARBLE"


@dataclass(frozen=True)
class Archive:
    path: Path
    prefix: str
    bounds: tuple[float, ...]
    min_zoom: int
    max_zoom: int
    mime: str
    credit: str

    def layer(self) -> dict:
        return {
            "url": self.prefix + "/{z}/{x}/{y}",
            "minZoom": self.min_zoom,
            "maxZoom": self.max_zoom,
            "credit": self.credit,
        }

    def tile(self, z: int, x: int, y: int) -> bytes | None:
        """Read XYZ tile bytes, translating to the south-origin MBTiles grid."""
        if not (
            self.min_zoom <= z <= self.max_zoom and 0 <= x < 1 << z and 0 <= y < 1 << z
        ):
            return None
        with closing(_open(self.path)) as db:
            row = db.execute(
                "SELECT tile_data FROM tiles WHERE zoom_level = ? "
                "AND tile_column = ? AND tile_row = ?",
                (z, x, (1 << z) - 1 - y),
            ).fetchone()
        return row[0] if row and isinstance(row[0], bytes) else None


def _open(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    db.setconfig(sqlite3.SQLITE_DBCONFIG_TRUSTED_SCHEMA, False)
    return db


def _archive(path: Path, prefix: str, setting: str) -> Archive:
    try:
        with closing(_open(path)) as db:
            meta = dict(db.execute("SELECT name, value FROM metadata"))
            if not db.execute(
                "SELECT zoom_level, tile_column, tile_row, tile_data FROM tiles LIMIT 1"
            ).fetchone():
                raise ValueError("the tiles table is empty")
        bounds = tuple(map(float, meta["bounds"].split(",")))
        west, south, east, north = bounds
        if not (-180 <= west < east <= 180 and -85.05113 <= south < north <= 85.05113):
            raise ValueError("expected west,south,east,north within Web Mercator")
        low, high = int(meta["minzoom"]), int(meta["maxzoom"])
        if not 0 <= low <= high <= 22:
            raise ValueError("expected 0 <= minzoom <= maxzoom <= 22")
        if meta.get("scheme", "tms") != "tms":
            raise ValueError("expected standard MBTiles TMS rows")
        mime = _MIME.get(meta["format"].lower())
        if not mime:
            raise ValueError("expected JPEG, PNG or WebP raster tiles")
        credit = meta.get("attribution", "")
        if setting == _REGION:
            credit = os.getenv("CONSTELLATION_INSIGHTS_ATTRIBUTION") or credit
        credit = credit.strip()
        if not credit:
            raise ValueError("supply a plain-text attribution")
    except (sqlite3.Error, AttributeError, KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"Invalid {setting} {path}: {exc}") from exc
    return Archive(path, prefix, bounds, low, high, mime, escape(credit))


def _regional() -> Archive:
    path = Path(os.environ[_REGION]).expanduser().resolve()
    return _archive(path, "/imagery", _REGION)


@cache
def _months(root: Path) -> dict[str, Archive]:
    """Keep the advertised months and registered routes aligned until restart."""
    archives = {}
    for month in range(1, 13):
        path = root / f"{month:02d}.mbtiles"
        if not path.is_file():
            continue
        resolved = path.resolve()
        if not resolved.is_relative_to(root):
            raise ValueError(f"Invalid {_MONTHS} file outside {root}: {path.name}")
        archives[str(month)] = _archive(resolved, f"/blue-marble/{month:02d}", _MONTHS)
    if not archives:
        raise ValueError(f"Invalid {_MONTHS} {root}: expected 01.mbtiles to 12.mbtiles")
    return archives


def _monthly() -> dict[str, Archive]:
    directory = os.getenv(_MONTHS)
    return _months(Path(directory).expanduser().resolve()) if directory else {}


def blue_marble(*, served: bool) -> dict | None:
    """Return month-indexed global layers only for pages with a tile server."""
    if not served:
        return None
    return {month: archive.layer() for month, archive in _monthly().items()} or None


def configuration(*, served: bool) -> dict | None:
    """Return a browser-safe layer description, or None for the online providers."""
    regional = os.getenv(_REGION)
    if not regional and not os.getenv(_MONTHS):
        return None
    if not served:
        # Standalone figures have no same-origin tile endpoint. Stay offline.
        return {"url": None}
    mode = os.getenv(
        "CONSTELLATION_INSIGHTS_IMAGERY", "offline" if regional else "hybrid"
    )
    if mode not in {"offline", "hybrid"}:
        raise ValueError("CONSTELLATION_INSIGHTS_IMAGERY must be offline or hybrid")
    if not regional:
        return {"url": None} if mode == "offline" else None
    archive = _regional()
    return {
        **archive.layer(),
        **({"online": True} if mode == "hybrid" else {}),
        "bounds": archive.bounds,
    }


def archives() -> tuple[Archive, ...]:
    """Resolve the configured archives; callers never supply a filesystem path."""
    regional = (_regional(),) if os.getenv(_REGION) else ()
    return (*regional, *_monthly().values())
