// US Naval Observatory solar coordinates and equation of time.
// https://aa.usno.navy.mil/faq/sun_approx
// Input is UTC Unix milliseconds. Angles returned are north/east positive.
function sunAt(ms) {
  const rad = Math.PI / 180;
  const days = (ms - 946728000000) / 86400000; // Days from JD 2451545 with UTC as UT
  const anomaly = (357.529 + 0.98560028 * days) * rad;
  const mean = (280.459 + 0.98564736 * days) % 360;
  const ecliptic = (mean + 1.915 * Math.sin(anomaly) + 0.02 * Math.sin(2 * anomaly)) * rad;
  const tilt = (23.439 - 0.00000036 * days) * rad;
  const ra = Math.atan2(Math.cos(tilt) * Math.sin(ecliptic), Math.cos(ecliptic)) / rad;
  const y = Math.sin(tilt) * Math.sin(ecliptic);
  const declination = Math.asin(y);

  // The equation of time in degrees is mean - ra. Subtract it and
  // Earth's rotation since UTC noon, wrapping the result into [-180, 180).
  const east = ra - mean - 360 * (days % 1);
  const lon = (((east % 360) + 540) % 360) - 180;
  const equatorial = Math.cos(declination);
  return {
    lat: declination / rad,
    lon,
    x: equatorial * Math.sin(lon * rad),
    y,
    z: equatorial * Math.cos(lon * rad),
    distanceAU: 1.00014 - 0.01671 * Math.cos(anomaly) - 0.00014 * Math.cos(2 * anomaly),
  };
}

// Geometric elevation of the Sun's center above the local horizon, in degrees.
function solarElevation(ms, lat, lon) {
  const { x, y, z } = sunAt(ms);
  const rad = Math.PI / 180;
  const equatorial = x * Math.sin(lon * rad) + z * Math.cos(lon * rad);
  const up = equatorial * Math.cos(lat * rad) + y * Math.sin(lat * rad);
  return Math.asin(Math.max(-1, Math.min(1, up))) / rad;
}
