# Globe imagery

These bundled backgrounds give geographic and solar context. They have their
own acquisition dates and stay fixed during orbital playback. The optional
[monthly Blue Marble layer](../../../../scripts/imagery/NASA.md) uses the
twelve 2004 composites by Reto Stöckli, NASA Earth Observatory, and changes
with the UTC replay month. Earth maps run from 180° W to 180° E, with north
at the top. The Sun uses Carrington coordinates.

| Texture | Source and credit | Display notes |
| --- | --- | --- |
| `day.webp` | [Blue Marble, August 2004](https://science.nasa.gov/earth/earth-observatory/blue-marble-next-generation/base-topography-bathymetry/) by Reto Stöckli, NASA Earth Observatory | Shaded topography and bathymetry |
| `night.webp` | [Black Marble, 2016](https://science.nasa.gov/earth/earth-observatory/earth-at-night/maps/) by Joshua Stevens, NASA Earth Observatory, using Suomi NPP VIIRS data from Miguel Román, NASA GSFC | Color composite with night lights |
| `clouds.webp` | [Earth Clouds](https://www.solarsystemscope.com/textures/) by Solar System Scope, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), resized and converted to WebP | Illustrative cloud cover based on NASA imagery. White indicates dense cloud. |
| `specular.webp` | [Daily Cloud Maps](https://github.com/matteason/daily-cloud-maps) by Matt Eason, [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/), resized and converted to WebP | White indicates water. |
| `sun.webp` | [Full Map of the Sun’s Surface](https://svs.gsfc.nasa.gov/30362/), NASA JPL | False-color 304 Å extreme ultraviolet composite from STEREO and SDO, 2012. The full map was resampled to 2:1 for spherical display. |
| `moon.jpg` | James Hastings-Trew / [JHT’s Planetary Pixel Emporium](http://planetpixelemporium.com/), distributed with CesiumJS 1.148.1; see the [creator’s copyright information](http://planetpixelemporium.com/planets.html) and [retained third-party notice](../vendor/cesium.LICENSE) | Original static lunar surface JPEG, copied without conversion. |

See [NASA’s media usage guidelines](https://www.nasa.gov/nasa-brand-center/images-and-media/).
This project is independent of NASA. Retain the credits and license links when
sharing the textures or a standalone visualization.

## Source files and conversion

Save each original under the local name in the table. The commands below use
libwebp 1.6.0 and run in the directory containing the originals.

| Local name | Original file | SHA-256 |
| --- | --- | --- |
| `day.jpg` | [NASA 5400 × 2700 JPEG](https://assets.science.nasa.gov/content/dam/science/esd/eo/images/bmng/bmng-topography-bathymetry/august/world.topo.bathy.200408.3x5400x2700.jpg) | `f76d7b94445e8975a755c849ddaa93ed07b7e01118fb0b7e6bc5546a68c18d5c` |
| `night.jpg` | [NASA 3600 × 1800 JPEG](https://assets.science.nasa.gov/content/dam/science/esd/eo/images/imagerecords/144000/144898/BlackMarble_2016_01deg.jpg) | `d87de751a264e4f8ff69c68de5dab9606daee87a6f15ae743c93200743bd7ec1` |
| `clouds8k.jpg` | [Solar System Scope 8192 × 4096 JPEG via Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Solarsystemscope_texture_8k_earth_clouds.jpg) | `c792eca228989d36ebb45d3ea6ff1198be5e21a25d70d2fbcb2124ffd14ba7f5` |
| `specular-base.png` | [Daily Cloud Maps 8192 × 4096 PNG](https://raw.githubusercontent.com/matteason/daily-cloud-maps/main/static_images/specular-base.png) | `0675f26f7d61824c9b08c5c4090e97d68a1c33af13fac698e71ca717d8b25f46` |
| `sun.tif` | [NASA SVS 4104 × 2304 TIFF](https://svs.gsfc.nasa.gov/vis/a030000/a030300/a030362/euvi_aia304_2012_carrington.tif) | `6235977f0fee5594786d8cde7bd4b0bb46db1f7755cf30cf625d0f1dc3e72ba5` |

```sh
cwebp -q 94 -m 6 -resize 4096 2048 day.jpg -o day.webp
cwebp -q 96 -m 6 night.jpg -o night.webp
cwebp -q 77 -m 6 -resize 4096 2048 clouds8k.jpg -o clouds.webp
cwebp -q 90 -m 6 -resize 4096 2048 specular-base.png -o specular.webp
cwebp -q 92 -m 6 -resize 2048 1024 sun.tif -o sun.webp
```

## Moon texture

`moon.jpg` is the unchanged `package/Build/Cesium/Assets/Textures/moonSmall.jpg`
from the [official CesiumJS 1.148.1 npm archive](https://registry.npmjs.org/cesium/-/cesium-1.148.1.tgz).
Its SHA-256 is `380fa69424e1cd2268816e346dc56393bd1c809b8e0cb078e705ec469a5847db`.
The archive’s SHA-256 is `296007749d5e2bc6797636d01aa37069dead33e1426bb945ddfbb411eab9c5c0`.

The package’s `LICENSE.md` credits “Data from JHT’s Planetary Pixel Emporium,”
copyright James Hastings-Trew, and links to the creator’s copyright information
above. Retain that third-party attribution when redistributing the texture;
Cesium’s Apache-2.0 software license is separate from this image’s credit.

Run `python scripts/cesium/vendor.py` after fetching the pinned archive as
described in that script. It verifies the archive checksum and copies the JPEG
to `src/constellation_insights/assets/textures/moon.jpg` without re-encoding it.

## Celestial background

`stars.webp` uses [Deep Star Maps 2020](https://svs.gsfc.nasa.gov/4851/)
by Ernie Wright, NASA/Goddard Space Flight Center Scientific Visualization Studio.
Gaia DR2 data courtesy of [ESA/Gaia/DPAC](https://gea.esac.esa.int/).
The map depicts cataloged stars in ICRF/J2000 equatorial coordinates. North is
at the top. Right ascension increases to the left from 0h at the center.

The [4096 × 2048 OpenEXR source](https://svs.gsfc.nasa.gov/vis/a000000/a004800/a004851/starmap_2020_4k.exr)
has SHA-256 `69b841cd048c2ef35543eb1c5819b322530e78aa4b0cab97ec1de3ef56a4ddcd`.
The conversion uses macOS ColorSync to encode linear RGB in sRGB for display.
The WebP texture retains the projection and clips highlights to the display range.

```sh
sips --matchTo "/System/Library/ColorSync/Profiles/sRGB Profile.icc" -s format png starmap_2020_4k.exr --out starmap.png
cwebp -q 65 -m 6 starmap.png -o stars.webp
```
