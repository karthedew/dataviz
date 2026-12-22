const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const context = vm.createContext({});
vm.runInContext(
  fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/ephemeris.js"), "utf8"),
  context,
);
const { sunAt, solarElevation } = context;

// NASA JPL Horizons DE441. See scripts/orbits/SUN.md for the independent queries.
// UTC, subsolar lat/lon, distance (AU), airless elevations at (0°, 0°) and Cochabamba.
const reference = [
  ["2000-01-01T12:00Z", -23.03243, 0.819834, 0.98332763, 66.952802, 28.347395],
  ["2024-03-20T03:06Z", -0.000014, 135.354787, 0.99586331, -45.356447, -63.453291],
  ["2024-06-20T20:51Z", 23.438226, -132.30363, 1.01619452, -38.13755, 12.772627],
  ["2024-09-22T12:44Z", 0.000062, -12.871478, 1.0035855, 77.128067, 35.787103],
  ["2024-12-21T09:20Z", -23.438396, 39.55873, 0.98373092, 45.018547, -5.937008],
  ["2026-12-15T00:00Z", -23.253147, 178.720935, 0.98434623, -66.714629, -15.642969],
  ["2026-12-15T06:00Z", -23.266295, 88.750976, 0.9843198, 1.144955, -42.059741],
  ["2026-12-15T07:30Z", -23.269507, 66.258496, 0.98431323, 21.704727, -27.523471],
  ["2026-12-15T12:00Z", -23.278961, -1.21892, 0.98429364, 66.689944, 30.238075],
  ["2026-12-15T18:00Z", -23.291141, -91.188756, 0.98426775, -1.094352, 64.847707],
  ["2026-12-16T04:00Z", -23.310365, 118.861645, 0.98422521, -26.316561, -49.207178],
];

function near(value, expected, tolerance) {
  assert.ok(
    Math.abs(value - expected) < tolerance,
    `${value} should be within ${tolerance} of ${expected}`,
  );
}

test("subsolar point and distance agree with Horizons across seasons and UTC hours", () => {
  for (const [utc, lat, lon, distance] of reference) {
    const sun = sunAt(Date.parse(utc));
    near(sun.lat, lat, 0.01);
    near(sun.lon, lon, 0.01);
    near(sun.distanceAU, distance, 0.0001);
    near(Math.hypot(sun.x, sun.y, sun.z), 1, 1e-12);
    near((Math.asin(sun.y) * 180) / Math.PI, lat, 0.01);
    near((Math.atan2(sun.x, sun.z) * 180) / Math.PI, lon, 0.01);
  }
});

test("geometric elevation matches airless observations above and below the horizon", () => {
  for (const [utc, , , , equator, cochabamba] of reference) {
    near(solarElevation(Date.parse(utc), 0, 0), equator, 0.01);
    near(solarElevation(Date.parse(utc), -17.3, -65.1), cochabamba, 0.01);
  }
});

test("crossing the dateline wraps longitude without flipping the light vector", () => {
  const before = sunAt(Date.parse("2026-12-14T23:54Z"));
  const after = sunAt(Date.parse("2026-12-14T23:56Z"));
  assert.ok(before.lon >= -180 && before.lon < -179);
  assert.ok(after.lon > 179 && after.lon < 180);
  assert.ok(before.x * after.x + before.y * after.y + before.z * after.z > 0.9999);
});

const globe = fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/globe.js"), "utf8");
vm.runInContext(globe, context);

test("the orthographic light rotates with the camera and matches the local elevation", () => {
  const rad = Math.PI / 180;
  for (const [utc, , , , , elevation] of reference) {
    const ms = Date.parse(utc);
    const sun = sunAt(ms);
    const [east, north, up] = context.orthographicSun(ms, sun.lon * rad, sun.lat * rad);
    near(east, 0, 1e-12);
    near(north, 0, 1e-12);
    near(up, 1, 1e-12);
    const light = context.orthographicSun(ms, -65.1 * rad, -17.3 * rad);
    near(Math.asin(light[2]) / rad, elevation, 0.01);
  }
  const ms = Date.parse("2026-12-15T06:00Z");
  const [east, north] = context.orthographicSun(ms, 0, 0);
  assert.ok(east > 0 && north < 0);
});

test("a standalone globe without the ephemeris can still provide a unit light vector", () => {
  const legacy = vm.createContext({});
  vm.runInContext(globe, legacy);
  near(Math.hypot(...legacy.orthographicSun(0, 0, 0)), 1, 1e-12);
});

test("the Sun in the paired view is overhead at the subsolar point at every epoch", () => {
  for (const file of ["vendor/three.js", "solar.js"]) {
    vm.runInContext(
      fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets", file), "utf8"),
      context,
    );
  }
  const earth = new context.THREE.Group();
  for (const [utc] of reference) {
    const sun = sunAt(Date.parse(utc));
    context.orientEarth(earth, sun);
    const normal = new context.THREE.Vector3(sun.x, sun.y, sun.z).applyQuaternion(earth.quaternion);
    near(normal.x, -1, 1e-12);
    near(normal.y, 0, 1e-12);
    near(normal.z, 0, 1e-12);
  }
  assert.equal(context.lightTime(1), "8m 19s");
  assert.equal(context.lightTime(0.9843), "8m 11s");
});
