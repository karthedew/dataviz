# Shared Earth imagery

[CesiumJS](https://cesium.com/cesiumjs/) renders Earth on the WGS84 ellipsoid in
WebGL 2. [Leaflet](https://leafletjs.com/) draws the 2D Web Mercator map. Both
read the same [tile settings](tiles.js). Zooming adds photographic detail to
the surface. Cesium drapes the imagery over a separate elevation mesh.

| View | Imagery | Availability |
| --- | --- | --- |
| Globe and map base | [NASA Blue Marble](textures/CREDITS.md), August 2004 | Local, including HTML exports |
| Globe at night | NASA Black Marble, 2016 | Local, including HTML exports |
| Detail levels 5–14 | [EOxCloudless 2016](https://maps.eox.at/), a Sentinel-2 mosaic | On demand from the public [EOX WMTS service](https://cloudless.eox.at/documentation/usage) |
| 3D relief | [Mapzen Terrain Tiles](https://registry.opendata.aws/terrain-tiles/) | On demand from AWS Open Data |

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
