# A local aerial view of downtown Denver

This optional example covers about 2.57 km on each side of the Colorado State
Capitol. The [USDA NAIP photograph](https://planetarycomputer.microsoft.com/api/stac/v1/collections/naip/items/co_m_3910417_nw_13_030_20230925_20240104)
was acquired on September 25, 2023. The image metadata identifies it as
public domain and requests the USDA credit below.
[USGS describes NAIP coverage and other imagery sources](https://www.usgs.gov/programs/national-geospatial-program/supporting-themes).
The photograph provides static geographic context for any replay date.

## Prepare the sample once

Skip to [Run disconnected](#run-disconnected) if `.local/denver.mbtiles`
already exists. Run the following from the repository root while connected.
The source is a cloud-optimized GeoTIFF. Read only the RGB window in its
first overview, at 60 cm per pixel. The full-resolution file is about 2 GB.

```sh
mkdir -p .local
uv run --no-project --with rasterio==1.5.2 python - <<'PY'
from pathlib import Path
import rasterio
from rasterio.windows import Window

url = (
    "https://naipeuwest.blob.core.windows.net/naip/v002/co/2023/"
    "co_030cm_2023/39104/m_3910417_nw_13_030_20230925_20240104.tif"
)
out = Path(".local/denver.tif")
if out.exists():
    raise FileExistsError(out)
window = Window(540, 365, 4288, 4288)
with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"):
    with rasterio.open(url, OVERVIEW_LEVEL=0) as src:
        rgb = src.read((1, 2, 3), window=window)
        transform = src.window_transform(window)
        crs = src.crs
with rasterio.open(
    out, "w", driver="GTiff", crs=crs, transform=transform,
    width=window.width, height=window.height, count=3, dtype="uint8",
    tiled=True, compress="deflate",
) as dst:
    dst.write(rgb)
    dst.update_tags(NAIP_URL=url, NAIP_DATE="2023-09-25")
PY
uv run scripts/imagery/pack.py .local/denver.tif .local/denver.mbtiles \
  --attribution 'NAIP imagery provided by USDA Farm Service Agency · Denver, 2023-09-25'
```

The crop coordinates above apply only to this image and overview. For other
regions, start with a licensed, georeferenced raster and use the
[general conversion instructions](../../src/constellation_insights/assets/tiles.md#offline-regional-imagery).
The sample converts to 744 PNG tiles at zoom levels 8–18, about 82 MiB.
Keep the MBTiles file outside Git. Only this archive is needed at runtime.

## Run disconnected

Install the application once with `uv sync --locked` while connected. Then run

```sh
CONSTELLATION_INSIGHTS_STORAGE=local \
CONSTELLATION_INSIGHTS_MBTILES="$PWD/.local/denver.mbtiles" \
  uv run --offline --locked constellation-insights serve
```

Open [Constellation Insights](http://127.0.0.1:8765/), choose **Places → View
offline imagery** and zoom in on the Capitol. Search for `Denver, CO` to pin
the city. Switch between **3D Globe** and **2D Map**. The browser's network
panel should show local requests under `/imagery/`. The globe needs WebGL 2
for regional imagery. The map also works without it.
