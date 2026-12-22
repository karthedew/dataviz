const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const atlas = vm.createContext({ icon: String });
for (const file of ["globe.js", "ground-track.js"]) {
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets", file), "utf8"), atlas);
}
const { groundTrackPeriod, groundTrackSegment, mountGroundTrack, orbitPosition } = atlas;
const { satellites, step_seconds } = require("../data/orbits.json");
const step = step_seconds * 1000;

test("a historic replay interpolates between samples but never across missing weeks", () => {
  const start = Date.UTC(2026, 11, 10);
  const sat = {positions: [[0,0,1], [0,0,2], [0,0,3], [0,0,4]]};
  const clock = atlas.orbitClock({start: new Date(start).toISOString(), segments: [
    {start, end:start + step, offset:0, stop:2},
    {start:start + 8 * step, end:start + 9 * step, offset:2, stop:4},
  ]}, [sat], step);
  assert.equal(clock(start - step), null);
  assert.equal(orbitPosition(sat, clock(start + step / 2))[2], 1.5);
  assert.equal(clock(start + 2 * step), null);
  assert.equal(orbitPosition(sat, clock(start + 8 * step))[2], 3);
  assert.equal(orbitPosition(sat, clock(start))[2], 1);
});

test("an unavailable period never produces an invented path", () => {
  const positions = [[0, 0, 0], [1, 1, 1]];
  for (const MEAN_MOTION of [0, -1, 1, undefined])
    assert.equal(groundTrackPeriod({ positions, elements: { MEAN_MOTION } }, step), null);
});

test("a nearly stationary satellite stays local at the date line with equal angular scales", () => {
  const sat = { positions: [[179.98, 0], [-180, 0.02], [-179.98, 0]] };
  const track = groundTrackSegment(sat, 0, 2);
  assert.ok(Math.abs(track.width - 0.04) < 1e-6);
  const [x, y] = track.locate(0, 179.98, 0);
  const [east, north] = track.locate(1, -180, 0.02);
  assert.ok(east > x && north < y);
  assert.ok(Math.abs(east - x - (y - north)) < 1e-6);
  const stationary = groundTrackSegment({ positions: [[-77, 0], [-77, 0]] }, 0, 1);
  assert.ok(!/Infinity|NaN/.test(stationary.path + stationary.grid));
});

test("a complete revolution preserves GPM's latitude excursions and small GOES motion", () => {
  const gpm = satellites.find((sat) => sat.id === "39574");
  const goes = satellites.find((sat) => sat.id === "60133");
  const minutes = groundTrackPeriod(gpm, step) * step / 60000;
  assert.ok(minutes > 92 && minutes < 95);
  const polar = groundTrackSegment(gpm, 0, groundTrackPeriod(gpm, step));
  assert.ok(polar.width > 330 && polar.width < 340);
  assert.ok(polar.height > 128 && polar.height < 132);
  const geo = groundTrackSegment(goes, 0, groundTrackPeriod(goes, step));
  assert.ok(geo.width < 1 && geo.height < 1);
});

test("SDO crosses its own trace near the equator on each of seven geosynchronous revolutions", () => {
  const sat = satellites.find((s) => s.id === "36395");
  const period = groundTrackPeriod(sat, step);
  const minutes = period * step / 60000;
  assert.ok(minutes > 1435 && minutes < 1437);
  for (let i = 0; i < 7; ++i) {
    const { coords, width, height } = groundTrackSegment(sat, i * period, period);
    assert.ok(width > 10 && width < 15);
    assert.ok(height > 69 && height < 71);
    // Northbound and southbound branches swap east/west order in this band.
    function separation(latitude) {
      let ascending, descending;
      for (let j = 1; j < coords.length; ++j) {
        const [a, x] = coords[j - 1], [b, y] = coords[j];
        if ((a < latitude) === (b < latitude)) continue;
        const lon = x + (y - x) * (latitude - a) / (b - a);
        if (a < b) ascending = lon;
        else descending = lon;
      }
      return ascending - descending;
    }
    assert.ok(separation(-1) * separation(1) < 0);
    const [lat, lon] = atlas.orbitCenter(sat, i * period + period / 4, step);
    assert.ok(Math.abs(lat) < 1 && Math.abs(lon + 102) < 1);
  }
});

test("GEO routes use every saved position and altitude in the displayed orbital period", () => {
  for (const sat of satellites.filter((s) => s.positions[0][2] > 30000)) {
    const period = groundTrackPeriod(sat, step);
    for (const frame of [0, 251.125, sat.positions.length - 1]) {
      const start = atlas.groundTrackStart(sat, frame, period);
      const { past, future } = atlas.orbitPath(sat, frame, step, false);
      assert.deepEqual(past[0], orbitPosition(sat, start));
      assert.deepEqual(future.at(-1), orbitPosition(sat, start + period));
      assert.deepEqual(past.at(-1), orbitPosition(sat, frame));
      assert.deepEqual(past.at(-1), future[0]);
      const points = new Set([...past, ...future]);
      for (let i = Math.ceil(start); i <= Math.floor(start + period); i++)
        assert.ok(points.has(sat.positions[i]));
    }
  }
});

test("low orbits show bounded arcs, expanding to a full sampled path when selected", () => {
  const sat = satellites.find((s) => s.id === "39574");
  const { past, future } = atlas.orbitPath(sat, 70.5, step, false);
  assert.deepEqual(past[0], orbitPosition(sat, 70.5 - 39 * 60000 / step));
  assert.deepEqual(future.at(-1), orbitPosition(sat, 70.5 + 30 * 60000 / step));
  assert.deepEqual(past.at(-1), future[0]);
  const selected = atlas.orbitPath(sat, 0, step, true);
  assert.equal(selected.past.length, 1);
  assert.deepEqual(selected.future.at(-1), orbitPosition(sat, groundTrackPeriod(sat, step)));
  assert.ok(selected.future.some(([, lat]) => lat > 64));
  assert.ok(selected.future.some(([, lat]) => lat < -64));
});

test("the moving dot stays in its orbit's longitude copy and only rebuilds on orbit changes", () => {
  const elements = {};
  const host = { querySelector: (key) =>
    elements[key] ??= { setAttribute(name, value) { this[name] = value; } },
  };
  for (const sat of satellites) {
    const render = mountGroundTrack(host, sat, step);
    const at = (frame) => render(frame, ...orbitPosition(sat, frame));
    const first = at(0);
    assert.equal(first, at(0.01));
    const period = groundTrackPeriod(sat, step);
    assert.notEqual(first, at(period + 0.01));
    const dot = elements[".track-dot"];
    for (const t of [period, 1.03 * period, 1.55 * period, 1.99 * period, sat.positions.length - 1]) {
      const points = at(t);
      assert.ok(dot.cx >= 0 && dot.cx <= 264 && dot.cy >= 0 && dot.cy <= 116);
      for (let i = 1; i < points.length; i++)
        assert.ok(Math.abs(points[i][1] - points[i-1][1]) < 180);
    }
    if (sat.id === "60133") assert.match(elements[".track-span"].textContent, /Zoomed/);
    if (sat.id === "43013") {
      at(0.01);
      assert.ok(dot.cx > 200);
      at(period - 0.01);
      assert.ok(dot.cx < 64);
    }
  }
});
