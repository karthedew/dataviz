const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/time-picker.js"), "utf8");
const end = "2026-12-16T04:00Z";

function picker({persist = false, weekly = false} = {}) {
  const nodes = {
    ".month-days": { querySelector: () => null },
    "#range-message": { classList: { toggle() {} } },
  };
  const $ = selector => nodes[selector] ??= {};
  const host = {
    querySelector: $, querySelectorAll: () => [], append() {},
    dataset: { calendar: JSON.stringify({
      bounds: ["2026-12-09T04:00Z", end], period: ["2026-12-15T04:00Z", end],
      presets: {"6h": 6, "24h": 24}, label: "Window", other: "platform=GOES+19", persist,
    }) },
  };
  const actions = [];
  const context = vm.createContext({
    URLSearchParams,
    location: { search: "", assign(url) { actions.push(url); } },
    document: { createElement: () => ({ submit() { actions.push([this.method, this.action]); } }) },
  });
  vm.runInContext(script, context);
  if (weekly) {
    context.timePicker(host, {publication: {end}}, {weeks: {[end]: "saved"}}, range => actions.push({...range}));
  } else context.bindTimeControl(host);
  return {
    $, host, actions,
    apply: () => $("form").onsubmit({ preventDefault() {} }),
    preset: () => $(".range-presets").onclick({target: {dataset: {hours: "6", index: "0"}}}),
    day: date => $(".month-days").onclick({target: {dataset: {day: String(Date.parse(date))}}}),
  };
}

test("calendar clicks replace a preset and clamp both edge days to the available UTC hours", () => {
  const {host, actions, apply, preset, day} = picker();
  assert.doesNotMatch(host.innerHTML, /go-live/);
  preset();
  day("2026-12-16");
  day("2026-12-09");
  apply();
  assert.deepEqual(Object.fromEntries(new URLSearchParams(actions[0])), {
    platform: "GOES 19", from: "2026-12-09T04:00Z", to: end,
  });
});

test("Apply saves a named preset or edited minutes while retaining other notebook choices", () => {
  const {$, actions, apply, preset} = picker({persist: true});
  preset();
  assert.deepEqual(actions, []);
  apply();
  assert.deepEqual(actions[0], ["post", "preferences/window/?platform=GOES+19&window=6h"]);
  for (const value of ["2026-12-09T03:59", "2026-12-16T04:00"]) {
    $("#range-from").value = value;
    $("#range-from").oninput();
    assert.equal($("#apply-range").disabled, true);
    apply();
    assert.equal(actions.length, 1);
  }
  $("#range-from").value = "2026-12-15T17:23";
  $("#range-from").oninput();
  apply();
  const [method, action] = actions[1];
  const target = new URL(action, "http://localhost/p/fire/");
  assert.equal(method, "post");
  assert.equal(target.pathname, "/p/fire/preferences/window/");
  assert.deepEqual(Object.fromEntries(target.searchParams), {
    platform: "GOES 19", from: "2026-12-15T17:23Z", to: end,
  });
});

test("weekly publication history still opens absolute UTC ranges and supports Live", () => {
  const {$, host, actions, apply, preset} = picker({weekly: true});
  assert.match(host.innerHTML, /go-live/);
  apply();
  preset();
  apply();
  $("#go-live").onclick();
  assert.deepEqual(actions, [
    {from: "2026-12-09T04:00Z", to: end},
    {from: "2026-12-15T22:00Z", to: end},
    {},
  ]);
});
