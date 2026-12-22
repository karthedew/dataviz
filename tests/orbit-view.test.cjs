const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const archive = require("../data/orbits.json");

function orbitHarness(search = "") {
  const satellites = archive.satellites.filter((s) => ["SDO", "GOES-19"].includes(s.name));
  const elements = new Map();
  function element(selector) {
    if (!elements.has(selector)) elements.set(selector, {
      listeners: new Map(),
      classList: { toggle() {}, remove() {}, contains() { return false; } },
      style: { setProperty() {} },
      setAttribute() {},
      addEventListener(name, listener) {
        const listeners = this.listeners.get(name) || [];
        listeners.push(listener);
        this.listeners.set(name, listeners);
      },
      dispatch(name, event) {
        for (const listener of this.listeners.get(name) || []) listener(event);
      },
      getBoundingClientRect: () => ({left:0, top:0}),
    });
    return elements.get(selector);
  }
  const document = {
    addEventListener() {},
    querySelector: (selector) => selector === "#altitude" ? null : element(selector),
    getElementById: (id) => element(".markers").innerHTML?.includes(id) ? element(id) : null,
  };
  const pen = {
    clearRect() {}, beginPath() {}, stroke() {}, setLineDash() {},
  };
  let view, camera, clouds;
  const context = vm.createContext({
    document, URLSearchParams, icons: {}, pages: null, textures: {},
    initial: { kind: "overview", orbits: { ...archive, satellites } },
    localStorage: { getItem: () => "off" },
    location: { search },
    createSpaceView(el, options) {
      view = options;
      return camera = {
        paths: { getContext: () => pen },
        project: () => ({ visible: false }),
        track(sat) { this.following = sat; },
        clouds(on) { clouds = on; options.change(); },
        update: options.change, fit: options.change, setView() {},
      };
    },
  });
  for (const file of ["globe.js", "ground-track.js", "navigation.js", "app.js"]) {
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets", file), "utf8"), context);
  }
  return {element, camera, clouds, satellites, view};
}

test("a saved clouds-off preference still starts SDO in true-scale Orbit view", () => {
  const {element, camera, clouds, satellites, view} = orbitHarness("?sat=SDO&view=orbit");
  assert.equal(clouds, false);
  assert.deepEqual(satellites.filter(view.visibleSatellite).map((s) => s.name), ["SDO"]);
  assert.equal(view.scaleHeight(35786), 1 + 35786 / 6378.137);
  element("#orbit-view").onclick();
  assert.equal(camera.following.name, "SDO");
  assert.equal(element("#speed").value, 0.025);
  element("#orbit-view").onclick();
  assert.equal(camera.following, null);
  assert.equal(element("#speed").value, 1);
  element("#return-earth").onclick();
  assert.ok(satellites.every(view.visibleSatellite));
  assert.ok(view.scaleHeight(35786) < 2);
});

function markerGesture(harness, dx, dy, {cancel = false, move = true, clickPointerId = 1} = {}) {
  const {element, satellites} = harness;
  const sat = satellites[0];
  const marker = element("craft-" + sat.id);
  // The visible label is a descendant of the marker button.
  const target = {closest: selector => /button|\.craft/.test(selector) ? marker : null};
  const event = {target, clientX:100, clientY:100, pointerId:1, button:0, buttons:1, isPrimary:true, detail:1};
  const space = element("#space");
  space.dispatch("pointerdown", event);
  const released = {...event, clientX:100 + dx, clientY:100 + dy, buttons:0};
  if (move) space.dispatch("pointermove", {...released, buttons:1});
  space.dispatch(cancel ? "pointercancel" : "pointerup", released);
  if (!cancel) {
    const click = {...released, pointerId:clickPointerId};
    marker.onclick(click);
    space.dispatch("click", click);
  }
  return {marker, sat, target, released};
}

test("a drag that stays inside a satellite button does not open its close-up", () => {
  const harness = orbitHarness();
  markerGesture(harness, 9, 6);
  assert.equal(harness.camera.following?.id, undefined, "movement beyond five pixels is a drag even inside a marker");
});

test("a satellite release beyond the drag threshold is rejected even without a pointermove event", () => {
  const harness = orbitHarness();
  markerGesture(harness, 9, 6, {move:false});
  assert.equal(harness.camera.following?.id, undefined);
});

test("a satellite tap and keyboard activation still select after a cancelled or completed drag", () => {
  const harness = orbitHarness();
  const cancelled = markerGesture(harness, 2, 1, {cancel:true});
  cancelled.marker.onclick(cancelled.released);
  assert.equal(harness.camera.following?.id, undefined, "cancellation invalidates a pending pointer selection");
  const {marker, sat, target} = markerGesture(harness, 2, 1);
  assert.equal(harness.camera.following?.id, sat.id, "a small movement remains a normal click");
  harness.element("#return-earth").onclick();
  markerGesture(harness, 9, 6);
  assert.equal(harness.camera.following?.id, undefined);
  marker.onclick({target, detail:0});
  assert.equal(harness.camera.following?.id, sat.id, "keyboard and programmatic activation do not require a pointer press");
});

test("a satellite click must belong to the pointer that started the press", () => {
  const harness = orbitHarness();
  markerGesture(harness, 2, 1, {clickPointerId:2});
  assert.equal(harness.camera.following?.id, undefined);
  const {sat} = markerGesture(harness, 2, 1);
  assert.equal(harness.camera.following?.id, sat.id, "the next matching pointer can still select");
});
