# Shared Earth imagery

[CesiumJS](https://cesium.com/cesiumjs/) renders Earth on the WGS84 ellipsoid in
WebGL 2. [Leaflet](https://leafletjs.com/) draws the 2D Web Mercator map. Both
read the same [tile settings](tiles.js). Zooming adds photographic detail to
the surface. Cesium drapes the imagery over a separate elevation mesh.

| View | Imagery | Availability |
| --- | --- | --- |
| Globe and map base | [NASA Blue Marble](textures/CREDITS.md), August 2004 | Local, including HTML exports |
| Seasonal imagery at levels 0–8 | [Blue Marble Next Generation](../../../scripts/imagery/NASA.md), 2004 | Optional monthly archives on the app server |
| Globe at night | NASA Black Marble, 2016 | Local, including HTML exports |
| Detail levels 9–14 with monthly imagery, otherwise 5–14 | [EOxCloudless 2016](https://maps.eox.at/), a Sentinel-2 mosaic | On demand from the public [EOX WMTS service](https://cloudless.eox.at/documentation/usage) |
| 3D relief | [Mapzen Terrain Tiles](https://registry.opendata.aws/terrain-tiles/) | On demand from AWS Open Data |
| Regional detail | [Raster MBTiles](#offline-regional-imagery) | A local archive can run offline or overlay the online mosaic |

Cesium selects tiles according to the camera view. At global scale the
daylight boundary follows the replay clock. At close range the globe fades
out night shading and uses a fixed northwest light to make slopes visible
in bright snow, plus slight haze on distant ridges. **Clouds** toggles the
static cloud overlay.

The detail layer requests 256 × 256 JPEG tiles from
`https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless_3857/default/g/{z}/{y}/{x}.jpg`.
Each zoom level doubles the number of tiles along each axis. At zoom 14 the nominal
spacing at the equator is about 9.6 metres per pixel. The provider receives the
requested tile coordinates. Navigation and playback require no account or API key.
Allow browser caching and keep traffic within [EOX fair use](https://cloudless.eox.at/documentation/faq).

Bundled imagery stays beneath the online layer. While offline, waiting for tiles
or outside coverage, the view can only enlarge the available imagery. The
2D map shows bundled Natural Earth outlines through zoom 6.

## Seasonal imagery

Follow the [NASA build and launch guide](../../../scripts/imagery/NASA.md)
to prepare `01.mbtiles` through `12.mbtiles`. Set
`CONSTELLATION_INSIGHTS_BLUE_MARBLE` to their directory. Both Earth views
request tiles from `/blue-marble/MM/{z}/{x}/{y}` on the app server. They use
the UTC month of the displayed time, choosing the nearest available month
around the calendar and preferring the earlier month on ties. A change
of month replaces only the NASA layer. The 2004 imagery provides seasonal
context, independent of the scientific observations.

Set `CONSTELLATION_INSIGHTS_IMAGERY=offline` to disable external imagery and
terrain. By default, the monthly archive alone enables hybrid mode, while
configuring a regional archive defaults to offline mode. The permanent
August texture covers the polar caps on the globe and stays underneath
the monthly tiles. Standalone exports use the bundled base and night lights.

## Offline regional imagery

Prepare a region while connected. Move one raster MBTiles file to the server and
use it from both Earth views on localhost or a private network. The file is separate
from scientific observations and stays outside the analytical bucket.

1. **Choose the source.** Use an orthophoto you can host and redistribute to the
   application's users. For US areas, [USGS describes how to obtain NAIP imagery
   through EarthExplorer](https://www.usgs.gov/the-national-map-data-delivery/gis-data-download).
   Check the selected product's license, acquisition date and credit. Use provider
   downloads or your own raster. Avoid bulk copying a public tile endpoint.
   [Google's tile policies](https://developers.google.com/maps/documentation/tile/policies)
   exclude offline use.
2. **Build a region.** From the repository root, give the
   [converter](../../../scripts/imagery/pack.py) one georeferenced 8-bit RGB file
   such as a GeoTIFF or JPEG 2000 image. Replace the example credit with the
   actual source and acquisition year. The first run uses `uv` to install
   Rasterio in an isolated environment. The serving application uses SQLite
   from Python's standard library.

   ```sh
   uv run scripts/imagery/pack.py region.tif .local/region.mbtiles \
     --attribution "USDA NAIP via USGS, acquisition year"
   ```

   Use a new output path. The converter reads bands 1–3 as RGB, honors a
   declared alpha band, and writes transparent PNG edges. It covers zoom 8
   through the nearest native level by default. Use `--min-zoom` to start
   closer for a small site or `--max-zoom` to bound the largest level.
   For a fixed area, each extra level has roughly four times as many tiles.
   Keep the original file and its provenance for analysis.
3. **Serve locally.** With the application already installed and a local store
   or bundled fixtures available, start the server in a disconnected environment.

   ```sh
   CONSTELLATION_INSIGHTS_STORAGE=local \
   CONSTELLATION_INSIGHTS_MBTILES="$PWD/.local/region.mbtiles" \
     uv run --offline --locked constellation-insights serve
   ```

   Select **Places → View offline imagery** or search within the region.
   Try the [downtown Denver example](../../../scripts/imagery/README.md).
   The same-origin endpoint
   `/imagery/{z}/{x}/{y}` translates XYZ coordinates to MBTiles rows. The
   browser requests tiles even when its network indicator says offline. NASA
   imagery stays underneath sparse regions. Local mode disables both EOX
   requests and Mapzen elevation downloads, so 3D uses a smooth ellipsoid.
   Embedded figures and single-file HTML exports have no tile server and
   use bundled imagery only in this mode. Restart with the variable unset
   to restore the default providers.

Existing [MBTiles archives](https://github.com/mapbox/mbtiles-spec/blob/master/1.3/spec.md)
can skip conversion. Use a trusted, closed archive with 256 × 256 Web Mercator
raster tiles, standard TMS rows and metadata for `format` (jpg, png or webp),
`bounds` (west, south, east, north in degrees), `minzoom`, `maxzoom` (0–22)
and plain-text `attribution`. For a missing or HTML credit, supply a plain-text
`CONSTELLATION_INSIGHTS_ATTRIBUTION` that meets the source terms. The app
serves one file read-only. Restart the server to change regions. All clients
with access to the server can request tiles in that file.

## Global coverage with a regional overlay

For a connected deployment, enable hybrid mode explicitly. Keep the usual
storage credentials for the scientific data.

```sh
CONSTELLATION_INSIGHTS_IMAGERY=hybrid \
CONSTELLATION_INSIGHTS_BLUE_MARBLE="$PWD/.local/blue-marble" \
CONSTELLATION_INSIGHTS_MBTILES="$PWD/.local/denver.mbtiles" \
  uv run --locked constellation-insights serve
```

Reload open pages after restarting. The 2D and 3D views draw the regional
archive above EOX. Outside the archive, at gaps or below its minimum zoom,
the global mosaic remains available. The globe uses online elevation.
These external requests reveal tile coordinates to the providers, including
when viewing the archive area. If the browser goes offline, the regional
layer and NASA base remain available while the server is reachable.

For a launch check, search for a city beyond the archive, such as Boulder
for the Denver example. Verify detailed imagery on the map and globe, then
switch to Denver and verify the regional credit and imagery.

## Terrain

[terrain.js](terrain.js) reads 256 × 256 [Terrarium](https://github.com/tilezen/joerd/blob/master/docs/formats.md#terrarium)
PNGs at `https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png`.
AWS receives the tile coordinates. The globe builds its first six geographic
levels locally. At finer levels it decodes heights in metres, samples a
33 × 33 grid with bilinear interpolation across source tile edges and feeds
Cesium's [heightmap provider](https://cesium.com/learn/cesiumjs/ref-doc/CustomHeightmapTerrainProvider.html).
The source zoom stops at 14. Each globe caches up to 96 decoded tiles and
allows eight concurrent elevation requests.

The relief has no vertical exaggeration. Negative values, including below-sea-level
land, are flattened to zero. Polar caps beyond Web Mercator coverage (about
85.05° north and south) use the ellipsoid. Missing tiles fall back to a coarser
mesh. These static data have varying dates, resolution and vertical references.
They may predate volcanic changes. Use the elevation readout for visual context.

## Attribution

[Mapzen and its terrain contributors](https://github.com/tilezen/joerd/blob/master/docs/attribution.md)
are credited on the globe and under **About the data → Elevation data sources**.
See the [regional source list](https://github.com/tilezen/joerd/blob/master/docs/data-sources.md)
for the underlying elevation models.

[EOxCloudless](https://maps.eox.at/) [https://cloudless.eox.at](https://cloudless.eox.at)
by [EOX IT Services GmbH](https://eox.at/) (Contains modified Copernicus Sentinel data 2016 & 2017).

The [2016 layer](https://cloudless.eox.at/license-non-commercial) uses
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The app displays the
tiles with separate boundaries, observation symbols and paths. Preserve the visible
credit in maps and screenshots. Newer EOX mosaics have different licensing terms.
