const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const asset = name => fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets", name), "utf8");
const end = "2026-12-16T04:00Z";

function picker({persist = false, weekly = false, search = "", storage} = {}) {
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
    location: { pathname: "/p/fire/", search, assign(url) { actions.push(url); } },
    ...(storage && { sessionStorage: storage }),
    document: {
      body: { append() {} },
      createElement: () => ({ submit() { actions.push([this.method, this.action]); } }),
    },
  });
  // The weekly page has no shell, so it must not need host.js.
  for (const name of weekly ? ["time-picker.js"] : ["host.js", "time-picker.js"]) vm.runInContext(asset(name), context);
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

test("a new range keeps what is selected now, not when the page was loaded", () => {
  for (const persist of [false, true]) {
    const {actions, apply, preset} = picker({persist, search: "?window=24h&sel.flare=f2&sel.flare.v=r1"});
    preset();
    apply();
    const address = persist ? actions[0][1] : actions[0];
    assert.deepEqual(Object.fromEntries(new URLSearchParams(address.split("?")[1])), {
      platform: "GOES 19", window: "6h", "sel.flare": "f2", "sel.flare.v": "r1",
    });
  }
});

test("a new range marks the selections it carries, for the next page of this tab", () => {
  for (const persist of [false, true]) {
    const items = new Map();
    const storage = { getItem: k => items.get(k) ?? null, setItem: (k, v) => items.set(k, v), removeItem: k => items.delete(k) };
    const {apply, preset} = picker({persist, search: "?window=24h&sel.flare=f2&sel.flare.v=r1", storage});
    preset();
    apply();
    assert.deepEqual(JSON.parse(items.get("ci.carried.1")), {
      pathname: "/p/fire/", shared: '[["sel.flare","f2"],["sel.flare.v","r1"]]',
    });
  }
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
