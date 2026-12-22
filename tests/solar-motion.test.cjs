const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const context = vm.createContext({});
const file = path.join(__dirname, "../src/constellation_insights/assets/solar-motion.js");
vm.runInContext(fs.readFileSync(file, "utf8"), context);
const { solarSynodicRate, solarRegionTracks, solarRegionAt, solarFlareAt } = context;
const day = 86_400_000;
const origin = Date.parse("2026-12-09T00:00Z");
const a = { id: "1", time: new Date(origin).toISOString(), lat: 11, lon: -5, spots: 4 };
const b = { ...a, time: new Date(origin + day).toISOString(), lat: 13, lon: 9, spots: 7 };

test("daily centers interpolate across the meridian without averaging measurements", () => {
  const [track, other] = solarRegionTracks([b, { ...a, id: "2", lat: -5 }, a]);
  const middle = solarRegionAt(track, origin + day / 2);
  assert.deepEqual({ ...middle }, { id: "1", lat: 12, lon: 2, estimated: true, report: a });
  assert.equal(solarRegionAt(track, origin + 0.6 * day).report, b);
  assert.equal(solarRegionAt(other, origin).lat, -5);
  assert.equal(solarRegionAt(track, origin + day).estimated, false);
});

test("short edge estimates use apparent differential rotation and respect gaps and limbs", () => {
  assert.equal(solarSynodicRate(0), 13.39);
  assert.equal(solarSynodicRate(30), solarSynodicRate(-30));
  assert.ok(Math.abs(solarSynodicRate(30) - 12.715) < 1e-10);
  const [single] = solarRegionTracks([{ ...a, lat: 0, lon: 0 }]);
  assert.equal(solarRegionAt(single, origin + day).lon, 13.39);
  assert.equal(solarRegionAt(single, origin - day).lon, -13.39);
  assert.equal(solarRegionAt(single, origin + day + 1), null);
  assert.equal(solarRegionAt(single, origin - day - 1), null);
  const [gap] = solarRegionTracks([a, { ...b, time: new Date(origin + 2 * day).toISOString() }]);
  assert.equal(solarRegionAt(gap, origin + day), null);
  assert.equal(solarRegionAt(gap, origin + 2 * day).lon, b.lon);
  const [limb] = solarRegionTracks([{ ...a, lon: 90 }]);
  assert.equal(solarRegionAt(limb, origin).lon, 90);
  assert.equal(solarRegionAt(limb, origin + 1), null);
});

test("flare trails follow measured locations or the estimated group, never an unlocated event", () => {
  const tracks = solarRegionTracks([a, b]);
  const peak = origin + day / 2;
  const event = { ...a, region: a.id, peak: new Date(peak).toISOString(), position_source: "region" };
  assert.equal(solarFlareAt(event, peak - 1, tracks), null);
  assert.equal(solarFlareAt(event, peak, []), null);
  assert.deepEqual({ ...solarFlareAt(event, peak, tracks) }, { lat: 12, lon: 2 });
  assert.deepEqual({ ...solarFlareAt(event, origin + day, tracks) }, { lat: 13, lon: 9 });
  const optical = { ...event, position_source: "optical" };
  assert.equal(solarFlareAt(optical, peak, tracks).lon, a.lon);
  assert.ok(solarFlareAt(optical, peak + day / 4, tracks).lon > a.lon);
  assert.equal(solarFlareAt({ ...optical, lon: 90 }, peak + 1, tracks), null);
  assert.equal(solarFlareAt({ ...optical, lat: null, lon: null }, peak, tracks), null);
});

test("all bundled daily reports are recovered exactly, including unknown spot counts", () => {
  const { regions, events } = require("../data/solar_events.json");
  const tracks = solarRegionTracks(regions);
  for (const report of regions) {
    const track = tracks.find((t) => t.id === report.id);
    const state = solarRegionAt(track, Date.parse(report.time));
    const { lat, lon, id } = report;
    assert.deepEqual({ ...state }, { lat, lon, id, report, estimated: false });
  }
  for (const event of events.filter((e) => e.position_source !== "region")) {
    const point = solarFlareAt(event, Date.parse(event.peak), tracks);
    if (!event.position_source || Math.abs(event.lon) > 90) assert.equal(point, null);
    else assert.deepEqual({ ...point }, { lat: event.lat, lon: event.lon });
  }
});
