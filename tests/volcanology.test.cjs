const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const test = require("node:test");

const context = vm.createContext({ icon: () => "" });
for (const file of ["replay.js", "terrain.js", "volcanology.js"]) {
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets", file), "utf8"), context);
}
const { localActivity, volcanoFrame, volcanoHours, trackTarget, volcanoTerrainLink } = context;
const hour = 3600000;
const site = {
  fire: [
    { time: hour, value: 5, distance_km: 6 },
    { time: hour, value: 10, distance_km: 5 },
    { time: hour, value: 3, distance_km: 5 },
    { time: hour + 100, value: 60, distance_km: 17 },
  ],
  earthquake: [
    { time: hour - 1, value: 1, distance_km: 4 },
    { time: hour + 75, value: 2, distance_km: 9 },
  ],
  reports: [
    { time: hour + 10, title: "First notice" },
    { time: hour + 200, title: "Update" },
  ],
};
test("heat, seismicity and USGS publication times use one cursor with no future readings", () => {
  const layers = localActivity(site, 10);
  const at = volcanoFrame(layers, hour, 1);
  assert.equal(at.report, undefined);
  assert.equal(at.observations[0].active.length, 3);
  assert.equal(at.observations[1].peak.value, 1);
  assert.equal(volcanoFrame(layers, hour + 10, 1).report.title, "First notice");
  const after = volcanoFrame(layers, 2 * hour, 1);
  assert.equal(after.report.title, "Update");
  assert.equal(after.observations[0].active.length, 0);
  assert.equal(after.observations[1].peak.value, 2);
  assert.equal(volcanoFrame(layers, 7 * 24 * hour, 1).issued, 2);
  const rewound = volcanoFrame(layers, hour - 2, 1);
  assert.equal(rewound.issued, 0);
  assert.equal(rewound.observations[1].peak, null);
});
test("radius filters points independently of issued notices and preserves the boundaries", () => {
  const layers = localActivity(site, 5);
  assert.equal(layers[0].rows.length, 2);
  assert.equal(layers[1].rows.length, 1);
  assert.equal(layers[2].rows.length, 2);
  const empty = volcanoFrame(localActivity({ fire: [], earthquake: [], reports: [] }, 25), 0, 6);
  assert.equal(empty.observations[0].peak, null);
  assert.equal(empty.report, undefined);
});
test("thermal track seeks to the strongest pixel of the matching acquisition and handles ties", () => {
  const [thermal, quakes, reports] = localActivity(site, 25);
  for (const delta of [-2, 0, 2]) {
    const match = trackTarget(thermal, hour + delta, 5);
    assert.equal(match.pixels, 3);
    assert.equal(match.value, 10);
    assert.equal(match.time, hour);
  }
  assert.equal(trackTarget(thermal, hour + 25, 5), undefined);
  assert.equal(trackTarget(reports, hour + 198, 3).title, "Update");
  assert.equal(trackTarget(quakes, hour - 1, 0).value, 1);
  assert.equal(trackTarget({ rows: [] }, 0, 1), undefined);
});
test("hour tracks encode maximum MW and count, including final cutoff", () => {
  const [thermal, quakes] = localActivity(site, 25);
  assert.deepEqual([...volcanoHours(thermal, 0, 2 * hour)], [0, 60]);
  assert.deepEqual([...volcanoHours(quakes, 0, 2 * hour)], [1, 1]);
  assert.deepEqual([...volcanoHours(thermal, 0, hour)], [10]);
});
test("View in 3D targets the selected summit using the notebook's Overview route", () => {
  const summit = { lat: 19.421, lon: -155.287 };
  assert.equal(volcanoTerrainLink(summit, null), "");
  const link = (slug, text, cls, query) => ({ slug, text, query });
  assert.deepEqual(volcanoTerrainLink(summit, link), {
    slug: "",
    text: "View in 3D",
    query: "?lat=19.421&amp;lon=-155.287&amp;height_km=9&amp;tilt=68&amp;heading=0",
  });
  assert.match(volcanoTerrainLink({ lat: 46.2, lon: -122.18 }, link).query, /lat=46.2&amp;lon=-122.18/);
  const crater = volcanoTerrainLink({ id: "mount-st-helens", lat: 46.2, lon: -122.18 }, link);
  assert.match(crater.query, /height_km=7&amp;tilt=65&amp;heading=180/);
  assert.equal(volcanoTerrainLink({ lat: 0 }, link), "");
});
