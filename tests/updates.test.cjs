const { test } = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");

function dashboard() {
  const events = {};
  const ui = { requests: 0, reloads: 0, buttons: [], snapshot: "first" };
  const on = (name, fn) => { events[name] = fn; };
  const window = {
    addEventListener: on,
    setInterval(fn, ms) { ui.tick = fn; ui.ms = ms; },
    location: { reload() { ui.reloads++; } },
    async fetch(url, options) {
      ui.requests++;
      assert.equal(url, "/api/snapshot");
      assert.equal(options.cache, "no-store");
      if (ui.offline) throw Error("unavailable");
      return { ok: true, json: async () => ({ snapshot: ui.snapshot }) };
    },
  };
  const document = {
    addEventListener: on,
    querySelector(selector) {
      if (selector === "header .actions") return { prepend(button) { ui.buttons.push(button); } };
      return ui.playing;
    },
    createElement() { return {}; },
  };
  const initial = { snapshot: "first", snapshotUrl: "/api/snapshot" };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../src/dataviz/assets/updates.js"), "utf8"),
    { window, document, initial });
  return { ui, document, events };
}

test("idle dashboards follow changed snapshots and recover after a missed poll", async () => {
  const { ui, document, events } = dashboard();
  assert.equal(ui.ms, 60000);
  await ui.tick();
  ui.snapshot = "next";
  document.hidden = true;
  await ui.tick();
  assert.equal(ui.requests, 1);
  document.hidden = false;
  ui.offline = true;
  await events.visibilitychange();
  assert.equal(ui.reloads, 0);
  ui.offline = false;
  await ui.tick();
  assert.equal(ui.reloads, 1);
});

for (const activity of ["playback", "pointerdown", "keydown", "wheel", "input"]) {
  test("preserves " + activity + " until the user accepts new data", async () => {
    const { ui, events } = dashboard();
    if (activity === "playback") ui.playing = true;
    else events[activity]();
    ui.snapshot = "next";
    await ui.tick();
    await ui.tick();
    assert.equal(ui.reloads, 0);
    assert.equal(ui.buttons.length, 1);
    ui.buttons[0].onclick();
    assert.equal(ui.reloads, 1);
  });
}
