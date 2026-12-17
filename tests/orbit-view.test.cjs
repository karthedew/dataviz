const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const archive = require("../data/orbits.json");

test("a saved clouds-off preference still starts SDO in true-scale Orbit view", () => {
  const satellites = archive.satellites.filter((s) => ["SDO", "GOES-19"].includes(s.name));
  const elements = new Map();
  function element(selector) {
    if (!elements.has(selector)) elements.set(selector, {
      classList: { toggle() {}, remove() {}, contains() { return false; } },
      style: { setProperty() {} },
      setAttribute() {},
      addEventListener() {},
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
    location: { search: "?sat=SDO&view=orbit" },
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
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/dataviz/assets", file), "utf8"), context);
  }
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
