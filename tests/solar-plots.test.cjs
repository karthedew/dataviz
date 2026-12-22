const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const catalog = require("../data/solar_events.json");

const context = vm.createContext({
  number: String,
  esc: String,
  icon: () => "",
  solarDate: String,
  dateLabel(ms, mode) {
    const iso = new Date(ms).toISOString();
    return mode === "date" ? iso.slice(0, 10) : iso.slice(11, 16);
  },
});
vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/solar-plots.js"), "utf8"), context);
const { solarPlots, solarFlareCounts } = context;

test("Kp retains the outlook alongside overlapping forecast intervals, including zeroes", () => {
  const end = "2026-12-16T14:00:00Z";
  const days = [{ date: "2026-12-16", product: "3-day", kp: 4 }];
  const observed = [{ time: "2026-12-16T09:00Z", kp: 0 }];
  const outlook = [{ date: "2026-12-16", kp: 3 }, { date: "2027-01-08", kp: 5 }];
  const intervals = [{ time: "2026-12-16T12:00Z", kp: 0 }, { time: "2026-12-16T15:00Z", kp: 4 }];
  const html = context.planetaryKp({ end, observed, days, intervals, outlook });
  assert.match(html, /Measured Kp 0/);
  assert.match(html, /3-day forecast 0/);
  assert.match(html, /3-day forecast 4/);
  assert.match(html, /2027-01-08 daily max UTC · 27-day outlook 5/);
  assert.doesNotMatch(html, /NaN|Infinity|undefined/);
  const legacy = context.planetaryKp({ end, observed, days });
  assert.match(legacy, /3-day forecast · daily max/);
  assert.match(legacy, /27-day outlook · unavailable/);
});

test("cumulative thresholds count every tied peak once and omit nonnumeric classes", () => {
  const peak = catalog.events[0].peak;
  const events = ["M1", "C2.5", "B5", "C2.50", "C", "unknown"].map(code => ({ class: code, peak }));
  const {points} = solarFlareCounts({...catalog, events});
  const steps = context.cumulativeFlares(points);
  assert.deepEqual(Array.from(steps, s => s.count), [4, 3, 1]);
  assert.equal(steps[0].code, "B5");
  assert.equal(steps.at(-1).code, "M1");
});

test("the fitted exponent uses log counts, one point per distinct flux", () => {
  const peak = catalog.events[0].peak;
  // Doubling peak flux quarters the cumulative count: N ∝ F^-2.
  const events = [...Array(12).fill("C1"), "C2", "C2", "C2", "C4"].map(code => ({ class: code, peak }));
  const {points} = solarFlareCounts({...catalog, events});
  const fit = context.flarePowerLaw(context.cumulativeFlares(points));
  assert.ok(Math.abs(fit.beta - 2) < 1e-10);
  assert.ok(Math.abs(fit.r2 - 1) < 1e-10);
  assert.ok(Math.abs(fit.predict(-6) - Math.log10(16)) < 1e-10);
  const single = context.flareThresholdPlot(points.slice(0, 12));
  assert.match(single, /≥ C1 · 12 flares/);
  assert.doesNotMatch(single, /R²|NaN|Infinity/);
});

test("wind traces break at missing bins, even when the other instrument is reporting", () => {
  const html = context.windPlot({ start: 0, step: 600000, speed: [400, null, 400], bz: [-1, 0, 1] });
  const paths = [...html.matchAll(/<path d="([^"]+)"/g)].map(match => match[1]);
  assert.deepEqual(paths.map(d => d.match(/M/g).length), [2, 1]);
  assert.doesNotMatch(html, /NaN|Infinity|undefined/);
});

test("the count scale stays at 1–300 without relabeling larger counts as 300", () => {
  const peak = catalog.events[0].peak;
  for (const n of [10, 301]) {
    const events = Array.from({length: n}, (_, i) => ({peak, class: i ? "C1" : "M1"}));
    const html = context.flareThresholdPlot(solarFlareCounts({...catalog, events}).points);
    assert.match(html, /bottom:0%"><span>1<\/span>/);
    assert.match(html, /bottom:100%"><span>300<\/span>/);
    assert.match(html, /≥ M1 · 1 flare/);
    if (n > 300) {
      assert.doesNotMatch(html, /≥ C1 · 300 flares/);
      assert.match(html, /301 flares/);
    }
  }
});

test("flare positions use the class decade and numeric multiplier, not the event count", () => {
  const peak = catalog.events[0].peak;
  const data = {...catalog, events: ["C1", "C2.5", "M1", "X20", "unknown"].map(c => ({class: c, peak}))};
  const {points} = solarFlareCounts(data);
  assert.equal(points.length, 4);
  assert.equal(points[2].logFlux - points[0].logFlux, 1);
  assert.ok(Math.abs(10 ** points[1].logFlux - 2.5e-6) < 1e-15);
  const html = solarPlots(data);
  assert.match(html, /2 C-class flares this week/);
  assert.match(html, /1 M-class flare this week/);
  assert.match(html, /1 without a numeric flux class/);
});

test("all flare classes include zeroes and unlocated events in a single peak window", () => {
  const { classes, days, total, counts } = solarFlareCounts(catalog);
  assert.deepEqual([...classes], ["A", "B", "C", "M", "X"]);
  assert.deepEqual({ ...counts }, { A: 0, B: 24, C: 17, M: 0, X: 0, Other: 0 });
  assert.equal(total, catalog.events.length);
  assert.deepEqual(days.map((d) => d.total).join(), "4,6,8,4,9,6,4,0");
  assert.equal(days[0].hours, 10);
  assert.equal(days.at(-1).hours, 14);
  assert.equal(days.reduce((n, d) => n + d.hours, 0), 168);
  const html = solarPlots(catalog);
  assert.match(html, /41 reported/);
  assert.match(html, /2026-12-09 14:00 – 2026-12-16 14:00 UTC/);
  assert.match(html, /aria-label="2026-12-09 UTC · 10 h · B 3 · C 1 · 4 total"/);
  assert.match(html, /aria-label="2026-12-16 UTC · 14 h · No reported peaks · 0 total"/);
  assert.equal(html.match(/role="img" tabindex="0"/g).length, days.length);
});

test("UTC midnight splits daily stacks and the exclusive cutoff omits the next date", () => {
  const start = "2026-12-28T00:00:00Z", end = "2027-01-04T00:00:00Z";
  const data = { start, end, events: [
    { peak: start, class: "a1.0" },
    { peak: "2027-01-01T00:30+01:00", class: "M3.1" },
    { peak: "2027-01-01T00:00Z", class: "X2" },
    { peak: "2027-01-01T23:59Z", class: "Missing" },
    { peak: "2027-01-02T00:00Z", class: "<script>" },
    { peak: end, class: "B4" },
  ] };
  const { days, total, counts } = solarFlareCounts(data);
  assert.equal(total, 5);
  assert.equal(days.length, 7);
  assert.equal(days[3].counts.M, 1);
  assert.equal(days[4].counts.X, 1);
  assert.deepEqual({ ...counts }, { A: 1, B: 0, C: 0, M: 1, X: 1, Other: 2 });
  const html = solarPlots(data);
  assert.match(html, /sp-Other/);
  assert.doesNotMatch(html, /<script>|partial/i);
});

test("an empty week retains zero-count classes without undefined shares or heights", () => {
  assert.equal(solarPlots(null), "");
  const html = solarPlots({ ...catalog, events: [] });
  assert.equal(html.match(/<li class="sp-/g).length, 5);
  assert.match(html, /0 reported/);
  assert.doesNotMatch(html, /NaN|Infinity|undefined/);
});
