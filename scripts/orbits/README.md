# Seven-day satellite replay

The notebooks can read [the saved tracks](../../data/orbits.json) offline.
Run `uv run --locked constellation-insights refresh` to publish an aligned week. To replace only the saved orbit file, run `uv run scripts/orbits/refresh.py`.
This downloads the [weather](https://celestrak.org/NORAD/elements/gp.php?GROUP=weather&FORMAT=json),
[Earth resources](https://celestrak.org/NORAD/elements/gp.php?GROUP=resource&FORMAT=json)
and [SDO](https://celestrak.org/NORAD/elements/gp.php?CATNR=36395&FORMAT=json)
feeds once each and writes a seven-day window ending at the most recent whole UTC hour.
Refresh outside notebook execution to avoid repeated requests to CelesTrak.

To reproduce the same window using the archived elements, run
`uv run scripts/orbits/refresh.py --rebuild --output /tmp/replay.json`.
The script declares its own dependencies. After the first run, use `uv run --offline`
with the same arguments to use cached packages.

## Add a group

Add a [constellation package](../../constellations/README.md). Each member uses
its own NORAD number unless the package specifies a shared CelesTrak group.
Run `uv run --locked constellation-insights validate` and then a fresh download.
The script rejects missing IDs, duplicate group assignments, propagation errors
and samples more than ten days from the element epoch before replacing the file.

Phenomenon tags describe mission capabilities. Each notebook's observation metadata
identifies the actual data provider. For example, [Landsat imagery can measure burn
severity](https://www.usgs.gov/landsat-missions/landsat-normalized-burn-ratio)
even when a fire notebook uses VIIRS detections. The December 2026 selection
excludes [Suomi NPP](https://www.nesdis.noaa.gov/suomi-national-polar-orbiting-partnership-suomi-npp-satellite)
and [Terra](https://science.nasa.gov/blogs/science-news/2026/11/17/nasas-terra-mission-to-end/),
whose science missions ended before the replay window.

## Coordinates and limits

Each record retains the original general perturbations elements, epoch and query URL.
[Skyfield](https://rhodesmill.org/skyfield/earth-satellites.html) propagates one set
per spacecraft with SGP4 and converts the result to [WGS84 geodetic coordinates](https://rhodesmill.org/skyfield/api-topos.html).
Position `i` is at `start + i × step_seconds`. Each triple contains east-positive
longitude and latitude in degrees, then height above the ellipsoid in kilometres.
The end points are inclusive, giving 3,361 samples per track at 180-second intervals.

The saved week uses December 15, 2026 elements for the original 12 spacecraft.
SDO (NORAD 36395) uses a December 16, 2026 epoch at 06:42:45 UTC.
The globe and map share these Earth-fixed samples, interpolating direction on
a sphere and height linearly. The selected track covers one mean orbital period.
Earth's rotation and SDO's inclined geosynchronous orbit produce its
[daily figure eight](https://science.nasa.gov/svs/sdo-figure-8/).

These are estimates for visualization. Error grows away from each element epoch,
especially across maneuvers. Rounding to 0.001° and 0.1 km controls file size.
Geostationary satellites such as GOES stay nearly fixed over the same longitude
as Earth rotates. For analysis of historical overpasses use time-matched
ephemerides and instrument swaths.
