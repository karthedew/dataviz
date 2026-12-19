# Solar direction

[ephemeris.js](../../src/constellation_insights/assets/ephemeris.js) evaluates the
[US Naval Observatory solar approximation](https://aa.usno.navy.mil/faq/sun_approx)
at a Unix UTC timestamp in milliseconds. The calculation runs locally.

- `sunAt(ms)` returns subsolar latitude and longitude in degrees, an Earth-fixed
  unit vector toward the Sun, and `distanceAU` in astronomical units. Positive
  latitude points north. Positive longitude points east. The viewer's x axis
  points to 90° E on the equator, y to the North Pole and z to 0° on the equator.
- The subsolar latitude equals solar declination. To locate solar noon, the
  calculation subtracts both the rotation since UTC noon and the equation of
  time, expressed in degrees. It wraps longitude into the range [−180°, 180°).
- `solarElevation(ms, lat, lon)` gives the geometric elevation of the Sun's
  center in degrees. It takes the inverse sine of the dot product of the Sun
  direction and the local surface normal. Negative values put the center
  below the horizon.

The model treats sunlight as parallel rays and uses UTC as an approximation
to astronomical universal time. It omits parallax, terrain, the solar disc's
angular size and atmospheric refraction. USNO estimates about one arcminute
accuracy in solar angular coordinates within two centuries of 2000. Use a
dedicated local ephemeris for precise sunrise and sunset times.

## Independent checks

Run `node --test tests/ephemeris.test.cjs` offline. The eleven reference epochs
include the 2024 equinoxes and solstices, the storm study and several hours of
the replay. To reproduce the constants, request the timestamps in the test
as `TLIST` entries in the [NASA JPL Horizons API](https://ssd-api.jpl.nasa.gov/doc/horizons.html).
The reference queries used DE441, target `10` (Sun), `EPHEM_TYPE=OBSERVER`,
`TIME_TYPE=UT`, `ANG_FORMAT=DEG`, `EXTRA_PREC=YES`, `APPARENT=AIRLESS` and
`RANGE_UNITS=AU`.

| Center | Site coordinates (longitude, latitude, height) | [Output quantities](https://ssd.jpl.nasa.gov/horizons/manual.html) |
| --- | --- | --- |
| `500@399` | Earth center | 2 and 20 for apparent right ascension, declination and distance |
| `coord@399` | `0,0,0` | 4 and 7 for elevation and Greenwich apparent sidereal time |
| `coord@399` | `-65.1,-17.3,0` | 4 for elevation at the Cochabamba study center |

For each reference longitude, subtract 15 times the Greenwich apparent
sidereal time in hours from apparent right ascension in degrees and wrap to
[−180°, 180°). Across these fixtures the largest absolute differences were
0.0027° in latitude, 0.0060° in longitude, 0.0045° in elevation and
0.000050 AU in distance. These are checks at the listed times only.
