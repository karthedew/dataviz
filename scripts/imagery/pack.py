# /// script
# requires-python = ">=3.12"
# dependencies = ["rasterio==1.5.2"]
# ///
"""Convert a local RGB orthophoto to an attributed, read-only regional tile set."""

import argparse
import math
import sqlite3
import warnings
from contextlib import closing
from pathlib import Path

import rasterio
from rasterio.enums import ColorInterp, Resampling
from rasterio.errors import NotGeoreferencedWarning
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from rasterio.vrt import WarpedVRT
from rasterio.warp import transform_bounds
from rasterio.windows import Window

WORLD = 2 * math.pi * 6378137  # Web Mercator circumference in projected metres.


def png(pixels):
    # The MBTiles grid supplies the georeferencing for each standalone PNG.
    with MemoryFile() as file, warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        with file.open(
            driver="PNG", width=256, height=256, count=4, dtype="uint8"
        ) as tile:
            tile.write(pixels)
        return file.read()


def level(source, extent, zoom):
    west, south, east, north = extent
    span = WORLD / (1 << zoom)
    x0 = math.floor((WORLD / 2 + west) / span)
    x1 = math.ceil((WORLD / 2 + east) / span)
    y0 = math.floor((WORLD / 2 - north) / span)
    y1 = math.ceil((WORLD / 2 - south) / span)
    grid = from_origin(
        x0 * span - WORLD / 2, WORLD / 2 - y0 * span, span / 256, span / 256
    )
    with WarpedVRT(
        source,
        crs="EPSG:3857",
        transform=grid,
        width=(x1 - x0) * 256,
        height=(y1 - y0) * 256,
        add_alpha=ColorInterp.alpha not in source.colorinterp,
        resampling=Resampling.average,
    ) as view:
        # The fourth source band can be near-infrared. Use only RGB and alpha.
        alpha = view.colorinterp.index(ColorInterp.alpha) + 1
        for y in range(y0, y1):
            for x in range(x0, x1):
                window = Window((x - x0) * 256, (y - y0) * 256, 256, 256)
                pixels = view.read([1, 2, 3, alpha], window=window)
                if pixels[3].any():
                    yield zoom, x, (1 << zoom) - 1 - y, png(pixels)


def pack(source, output, attribution, minimum, maximum):
    if not source.crs or source.count < 3 or source.dtypes[0] != "uint8":
        raise ValueError("Expected a georeferenced 8-bit RGB raster")
    bounds = transform_bounds(source.crs, "EPSG:4326", *source.bounds)
    west, south, east, north = bounds
    if not (
        -180 <= west < east <= 180 and -85.05112878 <= south < north <= 85.05112878
    ):
        raise ValueError(
            "Select one region inside Web Mercator without crossing the date line"
        )
    extent = transform_bounds(source.crs, "EPSG:3857", *source.bounds)
    with WarpedVRT(source, crs="EPSG:3857") as native:
        high = min(22, round(math.log2(WORLD / 256 / native.res[0])))
    if maximum is not None:
        high = min(high, maximum)
    low = minimum if minimum is not None else min(8, high)
    if not (0 <= low <= high):
        raise ValueError(f"Select min-zoom between 0 and {high}")
    metadata = {
        "name": output.stem,
        "format": "png",
        "attribution": attribution,
        "bounds": ",".join(map(str, bounds)),
        "minzoom": str(low),
        "maxzoom": str(high),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.touch(exist_ok=False)
    try:
        with closing(sqlite3.connect(output)) as db, db:
            db.execute("CREATE TABLE metadata(name TEXT PRIMARY KEY, value TEXT)")
            db.executemany("INSERT INTO metadata VALUES(?, ?)", metadata.items())
            db.execute(
                "CREATE TABLE tiles(zoom_level INTEGER, tile_column INTEGER, "
                "tile_row INTEGER, tile_data BLOB, "
                "PRIMARY KEY(zoom_level, tile_column, tile_row))"
            )
            for zoom in range(low, high + 1):
                tiles = db.executemany(
                    "INSERT INTO tiles VALUES(?,?,?,?)", level(source, extent, zoom)
                )
                print(f"Zoom {zoom}: {tiles.rowcount} tiles", flush=True)
                if not tiles.rowcount:
                    raise ValueError(
                        f"No visible pixels at zoom {zoom}. Increase --min-zoom."
                    )
    except BaseException:
        output.unlink(missing_ok=True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "source", type=Path, help="Local georeferenced 8-bit RGB raster"
    )
    parser.add_argument("output", type=Path, help="New .mbtiles archive")
    parser.add_argument(
        "--attribution", required=True, help="Plain-text imagery credit"
    )
    parser.add_argument("--min-zoom", type=int, help="Lowest detail level (default 8)")
    parser.add_argument(
        "--max-zoom", type=int, help="Limit detail below native resolution"
    )
    args = parser.parse_args()
    if not args.source.is_file() or not args.attribution.strip():
        parser.error("Supply a local imagery file and a nonempty attribution")
    with rasterio.open(args.source) as source:
        pack(
            source, args.output, args.attribution.strip(), args.min_zoom, args.max_zoom
        )


if __name__ == "__main__":
    main()
