const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const context = vm.createContext({
  esc: text => String(text).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll('"', "&quot;"),
  number: value => String(value),
  dateLabel: time => new Date(time).toISOString().slice(0, 16),
});
vm.runInContext(fs.readFileSync("src/constellation_insights/assets/soh.js", "utf8"), context);
vm.runInContext(fs.readFileSync("src/constellation_insights/assets/navigation.js", "utf8"), context);

test("engineering series keep registers and units separate and sort timestamps", () => {
  const groups = context.sohSeries([
    {metric:"Voltage", register:"A", unit:"V", value:2, time:20},
    {metric:"Voltage", register:"B", unit:"V", value:3, time:10},
    {metric:"Voltage", register:"A", unit:"V", value:1, time:10},
    {metric:"Voltage", register:"A", unit:"mV", value:5, time:10},
  ]);
  assert.equal(groups.length, 3);
  assert.equal(JSON.stringify(groups.find(group => group.register === "A" && group.unit === "V").rows.map(row => row.value)), "[1,2]");
});

test("history plots contain recorded numeric points, never status-text zeroes", () => {
  const rows = [{time:1000,value:4}, {time:2000,value:null,text:"Online"}, {time:3000,value:4}];
  const html = context.sohHistory(rows, "Reading <test>", "K");
  assert.equal((html.match(/<circle /g) || []).length, 2);
  assert.match(html, /Reading &lt;test>/);
  assert.doesNotMatch(html, /NaN|Infinity/);
  assert.equal(context.sohHistory(rows.slice(0, 2), "Reading", "K"), "");
});

test("cards preserve status wording, timestamps, and calibration register labels", () => {
  const html = context.sohCards([{metric:"Status", register:"register-name", unit:"", time:1000, value:null, text:"Recorded <state>"}]);
  assert.match(html, /Recorded &lt;state>/);
  assert.match(html, /register-name/);
  assert.match(html, /1970-01-01 00:00:01 UTC/);
  assert.doesNotMatch(html, /<svg/);
  const small = context.sohCards([{metric:"Coefficient", register:"test", unit:"1", time:1000, value:1.234567e-9}]);
  assert.match(small, /1.234567 × 10<sup>-9<\/sup>/);
});
