# /// script
# requires-python = ">=3.12"
# dependencies = ["opencv-python-headless==5.1.0.95", "numpy==2.5.5"]
# ///
"""Build monthly NASA Blue Marble basemaps for Constellation Insights."""

import argparse
import calendar
import hashlib
import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

import cv2
import numpy as np

SOURCE_SIZE = 21600
TILE = 256
ZOOM = 8
ROOT = Path(".local/blue-marble")
NASA = (
    "https://assets.science.nasa.gov/content/dam/science/esd/eo/images/"
    "bmng/bmng-topography-bathymetry"
)


def source_hashes(month):
    checksums = Path(__file__).with_suffix(".sha256").read_text().splitlines()
    expected = {name: digest for digest, name in map(str.split, checksums)}
    return {
        f"{x}{y}.jpg": expected[f"{month:02d}/{x}{y}.jpg"]
        for x in "ABCD"
        for y in (1, 2)
    }


def download(sources, month):
    """Fetch just one month of the 2004 NASA JPEGs into a temporary directory."""
    expected = source_hashes(month)
    directory = sources / f"{month:02d}"
    directory.mkdir()
    name = calendar.month_name[month].lower()
    prefix = f"{NASA}/{name}/world.topo.bathy.2004{month:02d}.3x21600x21600."

    def fetch(filename):
        path = directory / filename
        for attempt in range(3):
            try:
                with urlopen(prefix + path.name, timeout=90) as response:
                    length = response.headers.get("Content-Length")
                    size = int(length) if length is not None else None
                    limit = 150_000_000
                    if size is not None and not 0 < size <= limit:
                        raise ValueError(f"Unexpected file size for {path.name}")
                    digest = hashlib.sha256()
                    with path.open("wb") as file:
                        while block := response.read(1024 * 1024):
                            if file.tell() + len(block) > (size or limit):
                                raise ValueError(f"Oversized response for {path.name}")
                            digest.update(block)
                            file.write(block)
                        if size is not None and file.tell() != size:
                            raise OSError(f"Incomplete response for {path.name}")
                break
            except OSError:
                if attempt == 2:
                    raise
                time.sleep(2)
        if digest.hexdigest() != expected[filename]:
            raise ValueError(
                f"NASA source checksum mismatch for {month:02d}/{path.name}"
            )

    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(fetch, expected))


def projected_strips(image, hemisphere, width):
    """Sample pixel centers in the north or south half of the Earth.

    One NASA section is 90 degrees square. Its Web Mercator footprint spans
    one quarter of the map width and half its height. Longitudes are linear.
    Invert Mercator for the latitude of each output line. Sampling the global
    grid keeps every tile in a strip aligned, including both sides of 180°.
    """
    size = image.shape[0]
    x = (np.arange(width) + 0.5) * size / width - 0.5
    shape = (TILE, width)
    map_x = np.broadcast_to(x, shape).astype("float32")
    for start in range(0, 2 * width, TILE):
        y = hemisphere * 2 * width + start + np.arange(TILE) + 0.5
        lat = np.arctan(np.sinh(np.pi * (1 - y / (2 * width))))
        source_y = ((1 - hemisphere) - lat * 2 / np.pi) * size - 0.5
        map_y = np.broadcast_to(source_y[:, None], shape).astype("float32")
        yield (
            start,
            cv2.remap(
                image, map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
            ),
        )


def half(image):
    return cv2.resize(image, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)


def tiles(image, z, column, row, options):
    for y in range(0, image.shape[0], TILE):
        # The input runs north to south. MBTiles stores south-origin TMS rows.
        tms_row = (1 << z) - 1 - row - y // TILE
        for x in range(0, image.shape[1], TILE):
            pixels = image[y : y + TILE, x : x + TILE]
            ok, jpeg = cv2.imencode(".jpg", pixels, options)
            if not ok:
                raise ValueError(f"Could not encode tile at zoom {z}")
            yield z, column + x // TILE, tms_row, jpeg.tobytes()


def pyramid(directory, options, hashes, zoom=ZOOM, size=SOURCE_SIZE):
    """Stream one section at a time. Average uncompressed pixels for each level."""
    world = np.empty((4 * TILE, 4 * TILE, 3), dtype="uint8")
    width = TILE * (1 << (zoom - 2))
    for column, letter in enumerate("ABCD"):
        for row in (0, 1):
            path = directory / f"{letter}{row + 1}.jpg"
            with path.open("rb") as file:
                hashes[path.name] = hashlib.file_digest(file, "sha256").hexdigest()
            image = cv2.imread(str(path), cv2.IMREAD_COLOR)
            if image is None or image.shape != (size, size, 3):
                raise ValueError(f"Expected {size} × {size} RGB image at {path}")
            print(f"{directory.name}/{path.name}", flush=True)
            # Emit full-size tiles as we go. Keep only the next level in RAM.
            smaller = np.empty((width, width // 2, 3), dtype="uint8")
            for y, strip in projected_strips(image, row, width):
                yield from tiles(
                    strip,
                    zoom,
                    column * width // TILE,
                    (2 * row * width + y) // TILE,
                    options,
                )
                smaller[y // 2 : (y + TILE) // 2] = half(strip)
            del image
            for z in range(zoom - 1, 2, -1):
                n = 1 << (z - 2)
                yield from tiles(smaller, z, column * n, row * 2 * n, options)
                smaller = half(smaller)
            x, y = column * TILE, row * 2 * TILE
            world[y : y + 2 * TILE, x : x + TILE] = smaller
    for z in (2, 1, 0):
        yield from tiles(world, z, 0, 0, options)
        world = half(world)


def build(sources, output, month, quality, *, zoom=ZOOM, size=SOURCE_SIZE):
    """Create a complete database before making it visible to a running app."""
    target = output / f"{month:02d}.mbtiles"
    if target.exists():
        raise FileExistsError(target)
    output.mkdir(parents=True, exist_ok=True)
    options = [cv2.IMWRITE_JPEG_QUALITY, quality, cv2.IMWRITE_JPEG_OPTIMIZE, 1]
    hashes = {}
    stamp = f"{calendar.month_name[month]} 2004"
    with TemporaryDirectory(dir=output) as tmp:
        db_path = Path(tmp) / target.name
        with closing(sqlite3.connect(db_path)) as db, db:
            # Small pages avoid wasting kilobytes on nearly uniform ocean tiles.
            db.execute("PRAGMA page_size=512")
            db.execute("CREATE TABLE metadata(name TEXT PRIMARY KEY, value TEXT)")
            db.execute(
                "CREATE TABLE tiles(zoom_level INTEGER, tile_column INTEGER, "
                "tile_row INTEGER, tile_data BLOB, "
                "PRIMARY KEY(zoom_level, tile_column, tile_row))"
            )
            rows = pyramid(sources / f"{month:02d}", options, hashes, zoom, size)
            result = db.executemany("INSERT INTO tiles VALUES (?, ?, ?, ?)", rows)
            if result.rowcount != sum(4**z for z in range(zoom + 1)):
                raise ValueError("Incomplete Blue Marble pyramid")
            metadata = {
                "name": f"Blue Marble · {stamp}",
                "type": "baselayer",
                "format": "jpg",
                "scheme": "tms",
                "bounds": "-180,-85.05112878,180,85.05112878",
                "minzoom": "0",
                "maxzoom": str(zoom),
                "attribution": f"Blue Marble · NASA Earth Observatory, {stamp}",
                "description": "Blue Marble Next Generation with topography and bathymetry by Reto Stöckli",
                "source_sha256": json.dumps(hashes, sort_keys=True),
                "jpeg_quality": str(quality),
            }
            db.executemany("INSERT INTO metadata VALUES (?, ?)", metadata.items())
        target.hardlink_to(db_path)
    print(f"{target} · {target.stat().st_size:,} bytes", flush=True)


def complete(target, month, quality, *, check_sources):
    """Only skip an existing archive that matches the requested build."""
    try:
        with closing(
            sqlite3.connect(target.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            metadata = dict(db.execute("SELECT name, value FROM metadata"))
            if metadata["name"] != f"Blue Marble · {calendar.month_name[month]} 2004":
                return False
            if metadata["jpeg_quality"] != str(quality):
                return False
            hashes = json.loads(metadata["source_sha256"])
            if check_sources and hashes != source_hashes(month):
                return False
            counts = dict(
                db.execute("SELECT zoom_level, count(*) FROM tiles GROUP BY zoom_level")
            )
            return counts == {z: 4**z for z in range(ZOOM + 1)}
    except (sqlite3.Error, KeyError, TypeError, ValueError) as exc:
        print(f"Cannot verify {target}: {exc}")
        return False


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--month", type=int, choices=range(1, 13))
    selection.add_argument(
        "--all",
        action="store_true",
        help="Build all twelve months, skipping completed archives",
    )
    source = parser.add_mutually_exclusive_group()
    source.add_argument(
        "--download",
        action="store_true",
        help="Fetch and verify the source images from NASA",
    )
    source.add_argument(
        "--sources",
        type=Path,
        default=ROOT / ".sources",
        help="Local directory with MM/A1.jpg through MM/D2.jpg",
    )
    parser.add_argument("--output", type=Path, default=ROOT)
    parser.add_argument("--quality", type=int, default=78)
    args = parser.parse_args(argv)
    if not 1 <= args.quality <= 100:
        parser.error("Use JPEG quality between 1 and 100")
    cv2.setNumThreads(1)
    for month in range(1, 13) if args.all else [args.month]:
        target = args.output / f"{month:02d}.mbtiles"
        if target.exists():
            if args.all and complete(
                target, month, args.quality, check_sources=args.download
            ):
                print(f"Already built: {target}", flush=True)
                continue
            parser.error(
                f"Refusing to replace {target}. Check the archive or use another --output directory."
            )
        if args.download:
            print(
                f"Downloading {calendar.month_name[month]} 2004 from NASA", flush=True
            )
            with TemporaryDirectory() as tmp:
                download(Path(tmp), month)
                build(Path(tmp), args.output, month, args.quality)
        else:
            build(args.sources, args.output, month, args.quality)


if __name__ == "__main__":
    main()
