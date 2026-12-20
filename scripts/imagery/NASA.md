# Monthly Blue Marble basemaps

The map and globe use the 2004 monthly composites in
[Blue Marble Next Generation with topography and bathymetry](https://science.nasa.gov/earth/earth-observatory/blue-marble-next-generation/base-topography-bathymetry/).
Credit goes to Reto Stöckli, NASA Earth Observatory. The images provide
seasonal context. Snow, water and vegetation reflect the source year and
cannot establish conditions on a particular replay date.

## Download and build all twelve months

Run the [builder](blue_marble.py) from the repository root while connected.
It uses an isolated Python environment with OpenCV and NumPy. The running
server only needs the resulting MBTiles files. Git stores the builder and
[source checksums](blue_marble.sha256). No Git LFS setup is required.

```sh
uv run scripts/imagery/blue_marble.py --all --download
```

The complete source set totals 5.14 GB in transfer. At quality 78 the
twelve installed archives occupy **3.66 GB** (3,664,750,080 bytes) for
1,048,572 tiles. Allow about 4 GB for the permanent basemaps and 450 MB
of temporary storage, in addition to the Python environment.

The builder downloads one month at a time, verifies the eight source
images, publishes the complete archive and releases the temporary JPEGs.
If interrupted, run the command again. It skips months whose labels,
recorded source checksums, JPEG quality and tile counts match. It stops
on a mismatched archive so you can inspect it or select another directory.

## Build one month

```sh
uv run scripts/imagery/blue_marble.py --month 8 --download
```

This downloads the eight 500 m sections for August and builds
`.local/blue-marble/08.mbtiles`. At the default JPEG quality of 78,
the 421 MB download produces a 296 MB archive. Allow about 3 GB of
available memory for one builder. It decodes one 21,600 × 21,600
section at a time.

To build from previously saved NASA files, replace `--download` with
`--sources DIRECTORY`. Use names such as `DIRECTORY/08/A1.jpg` through
`DIRECTORY/08/D2.jpg`. The builder records source digests in the metadata
of every archive. Use `--output DIRECTORY` to generate a second copy,
for example when trying a different `--quality`. A completed file is
published only when all levels have been written. Existing files are
never overwritten.

## Serve and verify

Set `CONSTELLATION_INSIGHTS_BLUE_MARBLE` to the archive directory.
For an installed application with local observations and no external tile
requests, run

```sh
CONSTELLATION_INSIGHTS_STORAGE=local \
CONSTELLATION_INSIGHTS_BLUE_MARBLE="$PWD/.local/blue-marble" \
CONSTELLATION_INSIGHTS_IMAGERY=offline \
  uv run --offline --locked constellation-insights serve
```

Use `CONSTELLATION_INSIGHTS_IMAGERY=hybrid` to allow online imagery at
closer zooms and terrain on the globe. A [regional archive](README.md)
can still add local aerial detail. Restart after adding months and reload
the browser. The app uses the UTC month or the nearest installed month,
including across New Year.

Each archive holds 87,381 JPEG tiles, each 256 × 256 pixels, at zooms
0–8. At zoom 8 the Web Mercator grid has a spacing of about 611 m at
the equator and 470 m near Denver. The grid ends at about 85.05° north
and south. The builder samples pixel centers and averages uncompressed
pixels for the lower zoom levels. The server translates browser XYZ rows
to MBTiles TMS rows.

Run the [isolated builder tests](check_blue_marble.py) with
`uv run scripts/imagery/check_blue_marble.py`. The tests check geographic
orientation and section boundaries at every level of a miniature world,
checksums, interrupted downloads, resuming and failed builds. They use
synthetic inputs.
