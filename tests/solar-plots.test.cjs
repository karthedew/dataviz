const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const catalog = require("../data/solar_events.json");

const context = vm.createContext({
  number: String,
  dateLabel(ms, mode) {
    const iso = new Date(ms).toISOString();
    return mode === "date" ? iso.slice(0, 10) : iso.slice(11, 16);
  },
});
vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/dataviz/assets/solar-plots.js"), "utf8"), context);
const { solarPlots, solarFlareCounts } = context;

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
