"""Serve a regional overlay and monthly Blue Marble basemaps on the app origin."""

import os
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from functools import cache
from html import escape
from pathlib import Path

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

_MIME = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
}
_REGION = "CONSTELLATION_INSIGHTS_MBTILES"
_MONTHS = "CONSTELLATION_INSIGHTS_BLUE_MARBLE"


@dataclass(frozen=True)
class _Archive:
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

    def route(self) -> Route:
        return Route(self.prefix + "/{z:int}/{x:int}/{y:int}", self.serve)

    def serve(self, request: Request) -> Response:
        """Translate browser XYZ coordinates into the south-origin MBTiles grid."""
        z, x, y = (request.path_params[key] for key in ("z", "x", "y"))
        if not (self.min_zoom <= z <= self.max_zoom and x < 1 << z and y < 1 << z):
            return Response(status_code=404)
        with closing(_open(self.path)) as db:
            row = db.execute(
                "SELECT tile_data FROM tiles WHERE zoom_level = ? "
                "AND tile_column = ? AND tile_row = ?",
                (z, x, (1 << z) - 1 - y),
            ).fetchone()
        if not row or not isinstance(row[0], bytes):
            return Response(status_code=404)
        return Response(
            row[0],
            media_type=self.mime,
            headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-cache"},
        )


def _open(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    db.setconfig(sqlite3.SQLITE_DBCONFIG_TRUSTED_SCHEMA, False)
    return db


def _archive(path: Path, prefix: str, setting: str) -> _Archive:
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
    return _Archive(path, prefix, bounds, low, high, mime, escape(credit))


def _regional() -> _Archive:
    path = Path(os.environ[_REGION]).expanduser().resolve()
    return _archive(path, "/imagery", _REGION)


@cache
def _months(root: Path) -> dict[str, _Archive]:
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


def _monthly() -> dict[str, _Archive]:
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


def routes() -> list[Route]:
    """Bind each known archive directly. Requests never select filesystem paths."""
    routes = [_regional().route()] if os.getenv(_REGION) else []
    return [*routes, *(archive.route() for archive in _monthly().values())]
