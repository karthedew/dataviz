const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const ui = vm.createContext({
  esc: (s) => String(s).replaceAll("<", "&lt;").replaceAll(">", "&gt;"),
  number: String,
});
vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/study-plots.js"), "utf8"), ui);

function matrixRow(html, label) {
  const row = html.split('class="cmp-matrix"')[1].split(`scope="row">${label}</th>`)[1].split("</tr>")[0];
  return [...row.matchAll(/<td[^>]*>([^<]*)<\/td>/g)].map((m) => m[1]);
}

test("weekly plots avoid unsupported pages, empty observations and absent archives", () => {
  for (const kind of ["earthquake", "fire", "weather", "lightning", "volcanology", "storm"])
    assert.equal(ui.studyPlots({ kind }), "");
  for (const kind of ["overview", "space_weather"])
    assert.equal(ui.studyPlots({ kind, rows: [{ value: 3 }] }), "");
});

test("solar hours follow longitude across midnight and ignore missing coordinates", () => {
  assert.equal(ui.studySolarHour({ time: 0, lon: -90 }), 18);
  assert.equal(ui.studySolarHour({ time: 20 * 3600000, lon: 60 }), 0);
  assert.ok(Number.isNaN(ui.studySolarHour({ time: 0, lon: null })));
});

test("temperature differences use each station’s own median and keep empty hours separate", () => {
  const rows = [0, 4, 100, 108].map((value, i) => ({
    label: i < 2 ? "A" : "B", value, lat: 0, lon: 0, time: (i % 2) * 4 * 3600000,
  }));
  const html = ui.studyPlots({ kind: "weather", rows });
  assert.match(html, /P10 1.2 · P50 52 · P90 105.6 °C/);
  assert.deepEqual(matrixRow(html, "0–30° N"), ["-3", "+3", "—", "—", "—", "—"]);
  assert.match(html, /Independent of the minimum/);
});

test("fire counts use solar time and hemisphere boundaries, retaining singleton ranges", () => {
  const rows = [-30, 30, 90].map((lat) => ({ lat, lon: -15, time: 0, value: 1 }));
  const html = ui.studyPlots({ kind: "fire", rows });
  assert.doesNotMatch(html, /NaN|Infinity/);
  for (const band of ["30–60° N", "30–60° S", "60–90° N"])
    assert.deepEqual(matrixRow(html, band), ["0", "0", "0", "0", "0", "1"]);
});

test("energy and magnitude bins include their lower bound and handle missing depth", () => {
  const flashes = [9, 10, 50, 100, 500].map((value) => ({ lat: -3, value, time: 0, lon: -90 }));
  const html = ui.studyPlots({ kind: "lightning", rows: flashes });
  assert.deepEqual(matrixRow(html, "0–30° S"), ["1", "1", "1", "1", "1"]);
  const quakes = [{ value: 3, lat: 45, depth_km: -1 }, { value: 5, lat: 45 }];
  const seismic = ui.studyPlots({ kind: "earthquake", rows: quakes });
  assert.deepEqual(matrixRow(seismic, "30–60° N"), ["0", "1", "0", "0", "0", "1"]);
  assert.match(seismic, /P10 3 · P50 3 · P90 3 M/);
  assert.doesNotMatch(ui.studyPlots({ kind: "earthquake", rows: quakes.slice(1) }), /focal depth/);
});

test("storm comparison uses each case's own clock and escapes labels", () => {
  const start = "2026-01-01T02:00Z";
  const rows = [0, 5, 29].map((m) => ({ time: Date.parse(start) + m * 60000, value: 2 }));
  const choice = { title: "<Region>", start, end: "2026-01-01T02:30Z", rows };
  const model = { kind: "lightning", storms: { choices: [choice] } };
  const html = ui.studyPlots(model, { storm: true });
  assert.doesNotMatch(html, /<Region>/);
  assert.deepEqual(matrixRow(html, "&lt;Region&gt;"), ["1", "1", "0", "0", "0", "1"]);
});

test("volcanology counts distinct bulletins and includes the outer distance boundary", () => {
  const site = {
    name: "Summit", fire: [], reports: [{ url: "one" }, { url: "one" }],
    earthquake: [0, 5, 10, 25, 50].map((distance_km) => ({ distance_km })),
  };
  const html = ui.studyPlots({ kind: "volcanology", volcanology: { choices: [site] } });
  assert.deepEqual(matrixRow(html, "Summit"), ["0", "5", "1"]);
  assert.deepEqual(matrixRow(html.slice(html.indexOf("Epicenters")), "Summit"), ["2", "1", "1", "1"]);
});

test("minimum changes rebin daily quartiles, retain gaps and inspect the original outlier", () => {
  const elements = new Map();
  function $(id) {
    if (!elements.has(id)) elements.set(id, {});
    return elements.get(id);
  }
  const context = vm.createContext({
    esc: ui.esc, number: String, icon: () => "", $, chartView: () => {},
    dateLabel: ms => new Date(ms).toISOString().slice(0, 10),
  });
  for (const asset of ["study-plots.js", "science.js"])
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets", asset), "utf8"), context);
  context.setAnalysisParameter = () => {};
  const rows = [-100, 1, 2, 3, 4, 5, 6, 7, 99].map((value, i) => ({
    time: Date.UTC(2026, 11, i < 4 ? 25 : 27),
    label: "<instrument>", value,
  }));
  const model = { rows, source: { unit: "MW", variable: "Power" } };
  const diagnostic = $("#study-diagnostics");
  const selected = [];
  const inspect = i => selected.push(i);
  context.drawStudy(model, -100, inspect);
  assert.match(diagnostic.innerHTML, /9 of 9 readings/);
  assert.match(diagnostic.innerHTML, /2026-12-26 UTC · No selected readings/);
  assert.match(diagnostic.innerHTML, /\+4.5 MW from first to last/);
  assert.match(diagnostic.innerHTML, /data-extreme="0"/);
  assert.match(diagnostic.innerHTML, /data-extreme="8"/);
  assert.doesNotMatch(diagnostic.innerHTML, /<instrument>|NaN|Infinity/);
  context.drawStudy(model, 4, inspect);
  assert.match(diagnostic.innerHTML, /5 of 9 readings/);
  assert.match(diagnostic.innerHTML, /2026-12-25 UTC · No selected readings/);
  assert.match(diagnostic.innerHTML, /One populated interval/);
  assert.match(diagnostic.innerHTML, /above 10 MW/);
  assert.doesNotMatch(diagnostic.innerHTML, /data-extreme="0"/);
  const button = diagnostic.innerHTML.match(/data-extreme="(\d+)"/)[1];
  $(".dashboard-core").scrollIntoView = () => {};
  diagnostic.onclick({ target: { closest: () => ({ dataset: { extreme: button } }) } });
  assert.deepEqual(selected, [8]);
  context.drawStudy(model, 99, inspect);
  assert.match(diagnostic.innerHTML, /at least four/);
  assert.doesNotMatch(diagnostic.innerHTML, /data-extreme|NaN|Infinity/);
});

test("a zero interquartile range disables the outlier screen", () => {
  const model = {
    rows: Array.from({ length: 5 }, (_, id) => ({ id, time: id, value: 0 })),
    source: { unit: "°C", variable: "Temperature" },
  };
  ui.dateLabel = String;
  const html = ui.studyDiagnostics(model, model.rows);
  assert.match(html, /zero spread/);
  assert.doesNotMatch(html, /data-extreme|NaN|Infinity/);
});
