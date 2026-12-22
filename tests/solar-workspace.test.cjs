const assert = require("node:assert/strict");
const workspaceScript = require("./helpers/workspace-runtime.cjs");
const test = require("node:test");
const vm = require("node:vm");

// Small DOM adapter for the real custom element. The clock, draw, show, picking,
// replay painting and lifecycle methods all run from the shipped browser code.
function setup({ reduced = false } = {}) {
  const focus = { element: null }, registered = new Map(), frames = new Map();
  const sizes = [];
  let frameID = 0, scale = 5;
  class Element {
    constructor(tag = "div") {
      this.tag = tag;
      this.children = [];
      this.dataset = {};
      this.attributes = new Map();
      this.listeners = new Map();
      this.style = { setProperty(name, value) { this[name] = value; } };
    }
    setAttribute(key, value) {
      this.attributes.set(key, String(value));
      if (key === "data-id") this.dataset.id = String(value);
    }
    hasAttribute(key) { return this.attributes.has(key); }
    toggleAttribute(key, on) { if (on) this.setAttribute(key, ""); else this.attributes.delete(key); }
    addEventListener(type, listener) {
      this.listeners.set(type, [...(this.listeners.get(type) ?? []), listener]);
    }
    dispatch(type, target = this, extra = {}) {
      const event = { type, target, preventDefault() {}, stopImmediatePropagation() {}, ...extra };
      for (const listener of this.listeners.get(type) ?? []) listener(event);
    }
    closest(selector) {
      return selector === ".mark" && this.attributes.get("class") === "mark" ? this : this.parentNode?.closest(selector);
    }
    append(node) {
      if (node.parentNode) node.parentNode.children = node.parentNode.children.filter(x => x !== node);
      node.parentNode = this;
      this.children.push(node);
    }
    remove() {
      if (focus.element === this) focus.element = null;
      if (this.parentNode) this.parentNode.children = this.parentNode.children.filter(x => x !== this);
      this.parentNode = null;
    }
    set innerHTML(html) {
      for (const child of [...this.children]) child.remove();
      this.html = html;
      for (const match of html.matchAll(/<g class="mark"[^>]*data-id="([^"]+)"[^>]*>([\s\S]*?)<\/g>/g)) {
        const mark = new Element("g");
        mark.setAttribute("class", "mark");
        mark.setAttribute("data-id", match[1]);
        mark.innerHTML = match[2];
        this.append(mark);
      }
      if (!html.includes('<g class="mark"')) for (const match of html.matchAll(/<circle class="([^"]+)"/g)) {
        const circle = new Element("circle");
        circle.setAttribute("class", match[1]);
        this.append(circle);
      }
    }
    querySelectorAll(selector) {
      const found = this.children.filter(node => selector === "circle" ? node.tag === "circle" : node.attributes.get("class") === selector.slice(1));
      return [...found, ...this.children.flatMap(node => node.querySelectorAll(selector))];
    }
    querySelector(selector) { return this.querySelectorAll(selector)[0] ?? null; }
  }
  const context = vm.createContext({
    URL, setTimeout, clearTimeout, Date, HTMLElement: class {},
    CSSStyleSheet: class { replaceSync() {} },
    customElements: { get: name => registered.get(name), define: (name, value) => registered.set(name, value) },
    document: { baseURI: "https://example.test/", createElementNS: (_, tag) => new Element(tag) },
    addEventListener() {}, performance: { now: () => 0 },
    matchMedia: () => ({ matches: reduced }),
    ResizeObserver: class {
      constructor(callback) { this.callback = callback; sizes.push(this); }
      observe(target) { this.target = target; }
      disconnect() { this.target = null; }
    },
    requestAnimationFrame: callback => { frames.set(++frameID, callback); return frameID; },
    cancelAnimationFrame: id => frames.delete(id),
    clamp: (x, a, b) => Math.min(b, Math.max(a, x)),
  });
  vm.runInContext(workspaceScript(), context);
  const Disk = registered.get("ci-disk"), disk = new Disk();
  let nodes, state = { name: "flare", id: null, status: "empty" };
  disk.content = html => {
    disk.rendered = html;
    nodes = new Map(["svg", "canvas", ".unavailable", ".trouble", ".solar-time", ".solar-play", ".solar-restart", ".solar-rate", ".solar-tail", ".solar-mode", ".solar-grid", ".sky", ".solar-reported", ".solar-motion", ".solar-regions", ".solar-clock", ".solar-caption", ".solar-spikes", ".solar-dates", ".solar-window", ".solar-seek"].map(name => [name, new Element(name)]));
    nodes.get("canvas").getContext = () => null; // The supported no-WebGL fallback.
    nodes.get("svg").getScreenCTM = () => ({ a: scale, b: 0 });
    nodes.get(".solar-tail").value = "6";
    disk.shadowRoot = {
      querySelector: selector => nodes.get(selector),
      querySelectorAll: selector => nodes.get(".solar-motion").querySelectorAll(selector),
      get activeElement() { return focus.element; },
    };
  };
  const store = {
    state: () => state,
    move(time) { this.cursor = time; },
    select(view, id) {
      state = { name: "flare", id, status: id === null ? "empty" : "selected" };
      view.show(state);
      return true;
    },
    leave() {},
  };
  const start = Date.parse("2026-12-15T00:00Z"), peak = start + 600000;
  disk.spec = { name: "flare", seq: 1 };
  disk.store = store;
  disk.view = { pins: [["a", 0, 0]], hidden: 0, replay: {
    start: new Date(start).toISOString(), end: new Date(start + 3600000).toISOString(),
    events: [{ id: "a", peak: new Date(peak).toISOString(), class: "C1.0", lat: 0, lon: 0, position_source: "event" }], regions: [],
  } };
  disk.draw();
  disk.show(state);
  return { disk, store, start, peak, focus, frames, sizes,
    resize(value) { scale = value; for (const observer of sizes) if (observer.target) observer.callback(); },
    node: selector => nodes.get(selector), show: () => disk.show(state) };
}

test("resizing the Sun preserves original pixel-sized sunspots without resetting replay or selection", () => {
  const { disk, store, peak, node, resize, sizes } = setup();
  disk.view.replay.regions = [{ id: "1234", time: new Date(peak).toISOString(), lat: 0, lon: 0, spots: 4, area: 100 }];
  disk.draw();
  store.select(disk, "a");
  const selected = node(".solar-motion").children[0];
  const diameter = () => 2 * Number(/ry="([^"]+)"/.exec(node(".solar-regions").html)[1]);
  assert.ok(Math.abs(diameter() * 5 - 14.5) < 1e-9);
  assert.equal(node("svg").style["--ci-solar-pixel"], "0.2px");
  disk.playReplay(true);
  disk.replay.clock.advance(20);
  const time = disk.replay.clock.time;
  resize(10);
  assert.ok(Math.abs(diameter() * 10 - 14.5) < 1e-9);
  assert.equal(node("svg").style["--ci-solar-pixel"], "0.1px");
  assert.equal(disk.replay.clock.time, time);
  assert.equal(disk.replay.clock.playing, true);
  assert.equal(node(".solar-motion").children[0], selected);
  assert.equal(selected.ariaPressed, "true");
  assert.equal(sizes.length, 1, "redrawing reuses the size observer");
  disk.disconnectedCallback();
  assert.equal(sizes[0].target, null);
});

test("rebuilding or reconnecting the disk seeks its retained flare selection", () => {
  const { disk, store, start, peak, show } = setup();
  store.select(disk, "a");
  assert.equal(disk.replay.clock.time, peak);
  disk.view.replay = { ...disk.view.replay, start: new Date(start + 60000).toISOString() };
  disk.draw();
  show();
  assert.equal(disk.replay.clock.time, peak);
  disk.disconnectedCallback();
  disk.store = store;
  disk.draw();
  show();
  assert.equal(disk.replay.clock.time, peak);
});

test("keyboard focus pauses motion and selecting a flare retains its actual marker node", () => {
  const { disk, store, peak, focus, frames, node } = setup();
  disk.seekReplay(peak);
  disk.playReplay(true);
  const mark = node(".solar-motion").children.find(element => element.dataset.id === "a");
  focus.element = mark;
  node("svg").dispatch("focusin", mark);
  assert.equal(disk.replay.clock.playing, false);
  assert.equal(frames.size, 0);
  assert.equal(focus.element, mark);
  node("svg").dispatch("keydown", mark, { key: "Enter" });
  assert.equal(store.state().id, "a");
  assert.equal(disk.replay.clock.time, peak);
  assert.equal(node(".solar-motion").children[0], mark);
  assert.equal(focus.element, mark);
  disk.paintReplay();
  assert.equal(node(".solar-motion").children[0], mark);
  assert.equal(focus.element, mark);
});

test("selecting or pausing at a flare peak never freezes an arrival pulse over the marker", () => {
  const { disk, store, node, peak } = setup();
  store.select(disk, "a");
  const mark = node(".solar-motion").children[0];
  const pulse = mark.querySelector(".solar-pulse");
  assert.equal(mark.ariaPressed, "true");
  assert.equal(pulse.attributes.get("opacity"), "0");
  assert.equal(mark.querySelector(".solar-flash").attributes.get("opacity"), "0");
  disk.seekReplay(peak - 60000);
  disk.playReplay(true);
  disk.replay.clock.advance(20);
  disk.paintReplay();
  const arriving = node(".solar-motion").children[0];
  assert.ok(Number(arriving.querySelector(".solar-pulse").attributes.get("opacity")) > 0);
  assert.ok(Number(arriving.querySelector(".solar-flash").attributes.get("opacity")) > 0);
  disk.playReplay(false);
  assert.equal(arriving.querySelector(".solar-pulse").attributes.get("opacity"), "0");
  assert.equal(arriving.querySelector(".solar-flash").attributes.get("opacity"), "0");
  assert.equal(arriving.ariaPressed, "true");
});

test("flare arrivals restore the original bright core, expanding ring, and fading tail at every disk size", () => {
  const { disk, start, peak, node, resize } = setup();
  disk.view.replay.end = new Date(start + 24 * 3600000).toISOString();
  disk.draw();
  // Cross the peak exactly ten display milliseconds after starting playback.
  disk.seekReplay(peak - 10 * disk.replay.clock.speed);
  disk.playReplay(true);
  disk.replay.clock.advance(10);
  disk.paintReplay();
  const mark = node(".solar-motion").children[0];
  const ring = mark.querySelector(".solar-pulse"), core = mark.querySelector(".solar-flash");
  assert.ok(core, "an arrival includes the original radiant core, not just an outline");
  const near = (actual, expected) => assert.ok(Math.abs(actual - expected) < 1e-9, `${actual} != ${expected}`);
  const check = (age, scale) => {
    const pulse = Math.max(0, 1 - age / 1750);
    near(Number(ring.attributes.get("r")) * scale, 12 + (1 - pulse) * 19);
    near(Number(core.attributes.get("r")) * scale, 35);
    near(Number(ring.attributes.get("opacity")), pulse);
    near(Number(core.attributes.get("opacity")), pulse);
    const fade = (disk.replay.clock.time - peak) / (6 * 3600000);
    near(Number(mark.attributes.get("opacity") ?? mark.style.opacity), Math.max(pulse, 1 - .65 * fade));
  };
  check(0, 5);
  let now = 10;
  for (let step = 0; step < 7; step++) disk.replay.clock.advance(now += 125);
  disk.paintReplay();
  check(875, 5);
  resize(10);
  check(875, 10);
  assert.equal(node(".solar-motion").children[0], mark, "resizing preserves the arriving marker");
  for (let step = 0; step < 7; step++) disk.replay.clock.advance(now += 125);
  disk.paintReplay();
  check(1750, 10);
  assert.equal(node(".solar-motion").children[0], mark, "the tail remains after the arrival flash expires");
});

test("the replay timeline shows every peak and the chosen tail against UTC ticks", () => {
  const { disk, start, node } = setup();
  const peak = start + 12 * 3600000;
  disk.view.replay.end = new Date(start + 24 * 3600000).toISOString();
  disk.view.replay.events.push({ id: "b", peak: new Date(peak).toISOString(), class: "M1.0", lat: 0, lon: 0, position_source: "region" });
  disk.draw();
  assert.match(disk.rendered, /class="solar-seek"/);
  assert.equal((node(".solar-spikes").html.match(/<i /g) || []).length, 2);
  assert.match(node(".solar-spikes").html, /left:50%;height:100%/);
  assert.match(node(".solar-dates").html, />06:00</);
  disk.seekReplay(peak);
  assert.equal(node(".solar-window").style.left, "25%");
  assert.equal(node(".solar-window").style.width, "25%");
  node(".solar-tail").value = "1";
  node(".solar-tail").onchange();
  assert.ok(Math.abs(parseFloat(node(".solar-window").style.width) - 100 / 24) < 1e-9);
  node(".solar-mode").onclick();
  assert.equal(node(".solar-seek").dataset.active, "false");
});

test("region proxy markers and the Map guide disclose how to read flare locations", () => {
  const { disk, peak, node } = setup();
  disk.view.replay.events[0].position_source = "region";
  disk.view.replay.events[0].region = "1234";
  disk.view.replay.regions = [{ id: "1234", time: new Date(peak).toISOString(), lat: 0, lon: 0, spots: 4, area: 20 }];
  disk.draw();
  assert.match(disk.rendered, /data-position="region"/);
  assert.match(disk.rendered, /Flare position/);
  assert.match(disk.rendered, /Region center proxy/);
  assert.match(disk.rendered, /<summary>Map guide<\/summary>/);
  disk.seekReplay(peak);
  const mark = node(".solar-motion").children.find(element => element.dataset.id === "a");
  assert.equal(mark.attributes.get("data-position"), "region");
  assert.match(mark.attributes.get("aria-label"), /Region center proxy/);
});

test("reduced motion retains the timeline and selection without surface rotation or pulses", () => {
  const { disk, peak, node, store } = setup({ reduced: true });
  const surfaceTimes = [];
  disk.replay.surface.draw = time => surfaceTimes.push(time);
  store.select(disk, "a");
  assert.equal(disk.replay.clock.time, peak);
  disk.seekReplay(peak - 60000);
  disk.playReplay(true);
  disk.replay.clock.advance(20);
  disk.paintReplay();
  assert.equal(disk.replay.clock.playing, true);
  assert.ok(surfaceTimes.length && surfaceTimes.every(time => time === 0));
  const mark = node(".solar-motion").children[0];
  assert.equal(mark.querySelector(".solar-pulse").attributes.get("opacity"), "0");
  assert.equal(mark.querySelector(".solar-flash").attributes.get("opacity"), "0");
  assert.match(node(".solar-spikes").html, /<i /);
  assert.equal(mark.ariaPressed, "true");
});
