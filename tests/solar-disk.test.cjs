const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const file = path.join(__dirname, "../src/constellation_insights/assets/solar-disk.js");
function diskContext(overrides = {}) {
  const ctx = vm.createContext({
    dateLabel: (ms) => new Date(ms).toISOString(),
    esc: String,
    icon: String,
    number: String,
    ...overrides,
  });
  vm.runInContext(fs.readFileSync(file, "utf8"), ctx);
  return ctx;
}
const disk = diskContext();
const observations = require("../data/solar_events.json");

test("orthographic solar disk is north up and west right with no invented positions", () => {
  assert.equal(disk.solarDiskPoint({ lat: 0, lon: 0 }).x, 50);
  assert.equal(disk.solarDiskPoint({ lat: 0, lon: 90 }).x, 100);
  assert.equal(disk.solarDiskPoint({ lat: 0, lon: -90 }).x, 0);
  assert.equal(disk.solarDiskPoint({ lat: 90, lon: 0 }).y, 0);
  assert.equal(disk.solarDiskPoint({ lat: -90, lon: 0 }).y, 100);
  assert.ok(Math.abs(disk.solarDiskPoint({ lat: 60, lon: 90 }).x - 75) < 1e-8);
  for (const point of [{}, { lat: null, lon: null }, { lat: 1, lon: 95 }, { lat: NaN, lon: 0 }])
    assert.equal(disk.solarDiskPoint(point), null);
});

test("only the specified NOAA region report can populate spot measurements", () => {
  const event = { region: "12", region_time: "2026-12-10T00:00:00Z" };
  const reports = [
    { id: "12", time: "2026-12-09T00:00:00Z" },
    { id: "22", time: event.region_time },
    { id: "12", time: "2026-12-10T00:00:00+00:00" },
  ];
  assert.equal(disk.solarRegionFor(event, reports), reports[2]);
  assert.equal(disk.solarRegionFor(event, reports.slice(0, 2)), null);
  assert.equal(disk.solarRegionFor({ region: "12" }, reports), null);
});

test("flare catalog opens at the latest report even without coordinates and honors deep links", () => {
  const regions = [{ id: "33", time: "2026-12-10T00:00:00Z" }];
  const matched = { region: "33", region_time: regions[0].time, lat: 20, lon: 30 };
  const events = [
    { id: "a", class: "X1.1" },
    { id: "b", class: "X1.0", lat: 30, lon: 10 },
    { id: "c", class: "C9.9", ...matched },
    { id: "d", class: "M1.2", ...matched },
  ];
  assert.equal(disk.solarDiskInitial(events), events[0]);
  assert.equal(disk.solarDiskInitial(events, "d"), events[3]);
  assert.equal(disk.solarDiskInitial(events, "expired"), events[0]);
  assert.equal(disk.solarDiskInitial([]), null);
  const groups = disk.solarDiskGroups(events);
  assert.equal(groups.length, 2);
  assert.deepEqual([...groups[1].events], events.slice(2));
});

test("forecast preserves missing probabilities and separate issue times", () => {
  const { forecast } = observations;
  const day = { ...forecast.days[0], m: 0, x: null, kp: 3.67 };
  const html = disk.solarForecast({ ...forecast, days: [day] });
  assert.ok(html.includes("0%") && html.includes("3.67") && !html.includes("3.67%"));
  assert.ok(!html.includes("X-class flare") && !html.includes("null%"));
  assert.ok(html.includes(new Date(forecast.issued).toISOString()));
  assert.ok(html.includes(new Date(forecast.kp_issued).toISOString()));
  assert.match(disk.solarForecast(null), /No published forecast/);
});

test("each published location links to its own flare and sunspot group", () => {
  const { events, regions } = observations;
  const plotted = disk.solarDiskGroups(events).flatMap((g) => g.events);
  for (const event of events) {
    const report = disk.solarRegionFor(event, regions);
    const html = disk.solarDiskDetails(event, report);
    if (event.position_source === "region") assert.ok(html.includes("Region center"));
    if (event.position_source === "optical") assert.ok(html.includes("Optical flare"));
    assert.equal(plotted.includes(event), Boolean(event.location) && Math.abs(event.lon) <= 90);
    if (report) {
      assert.ok(html.includes("NOAA region " + report.id));
      assert.ok(html.includes("Sunspots"));
    } else assert.ok(!html.includes("Sunspots"));
  }
  assert.match(disk.solarDiskLayout(observations), /NOAA forecast/);
});

test("selecting a shared marker cycles every event and updates the flare deep link", () => {
  const buttons = [];
  const ui = {};
  const $ = (selector) => ui[selector] ??= {
    value: "", style: {}, classList: { toggle() {} }, querySelectorAll: () => buttons,
  };
  const navigated = [];
  const analysis = new Map();
  const ctx = diskContext({
    setAnalysisParameter: (k, v) => analysis.set(k, v),
    $, pages: null, location: { search: "?view=flares" }, URLSearchParams,
    history: { replaceState: (_, __, url) => navigated.push(new URLSearchParams(url)) },
  });
  $("#sd-filter").value = "all";
  const events = ["a", "b", "c"].map((id) => ({
    id, lat: 5, lon: 70, class: "C1.2", location: "N05W70",
    start: "2026-12-15T10:01:00Z", peak: "2026-12-15T10:05:00Z", end: null,
  }));
  const data = { events, regions: [] };
  ctx.mountSolarDisk(data, { query: new URLSearchParams() });
  const target = { closest: () => ({ dataset: { site: 0 } }) };
  for (const _ of events) $("#sd-pins").onclick({ target });
  assert.deepEqual(new Set(navigated.map((q) => q.get("flare"))), new Set(events.map((e) => e.id)));
  assert.ok(navigated.every((q) => q.get("view") === "flares"));
  assert.equal(analysis.get("flare"), navigated.at(-1).get("flare"));
  $("#sd-day").value = "2000-01-01";
  $("#sd-day").onchange();
  assert.equal(navigated.at(-1).get("flare"), null);
  assert.equal(analysis.get("day"), "2000-01-01");
  assert.equal(analysis.get("flare"), undefined);
  assert.match($(".sd-detail").innerHTML, /No events/);
});
