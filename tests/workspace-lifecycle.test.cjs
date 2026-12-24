const assert = require("node:assert/strict");
const workspaceScript = require("./helpers/workspace-runtime.cjs");
const test = require("node:test");
const vm = require("node:vm");

function setup() {
  const registered = new Map(), ports = [], observers = [], listeners = [], styles = [];
  const context = vm.createContext({
    URL, setTimeout, clearTimeout, Date, HTMLElement: class {},
    CSSStyleSheet: class { replaceSync(value) { styles.push(value); } },
    customElements: { get: name => registered.get(name), define: (name, value) => registered.set(name, value) },
    document: { baseURI: "https://example.test/" },
    addEventListener(type, listener) { listeners.push({ type, listener }); }, removeEventListener() {},
    MessageChannel: class {
      constructor() {
        this.port1 = { postMessage() {}, close() { this.closed = true; } };
        this.port2 = {};
        ports.push(this.port1);
      }
    },
    MutationObserver: class {
      constructor(callback) { this.callback = callback; observers.push(this); }
      observe() {}
      disconnect() {}
    },
  });
  const load = () => vm.runInContext(workspaceScript(), context);
  load();
  return { registered, ports, observers, listeners, styles, load };
}

test("multiple notebook outputs reuse the bundle's registrations, styles and host listener", () => {
  const { registered, listeners, styles, load } = setup();
  const first = [...registered];
  assert.deepEqual([...registered.keys()].sort(), [
    "ci-details", "ci-disk", "ci-frame", "ci-link", "ci-marks", "ci-open", "ci-planetary-kp",
    "ci-result", "ci-series", "ci-share", "ci-solar-activity", "ci-space-weather-forecast",
    "ci-table", "ci-theme",
  ]);
  assert.equal(styles.length, 1);
  assert.match(styles[0], /\.grid \{ stroke:/);
  assert.match(styles[0], /\.solar-window/);
  assert.equal(listeners.length, 1);
  assert.equal(listeners[0].type, "message");
  load();
  assert.deepEqual([...registered], first);
  assert.equal(styles.length, 1);
  assert.equal(listeners.length, 1);
});

test("a replaced Atlas port cannot publish a stale selection through its old handler", () => {
  const { registered, ports } = setup();
  const frame = new (registered.get("ci-frame"))();
  let state = { name: "flare", scope: "data-1", id: null, status: "empty" };
  const selected = [];
  frame.spec = { name: "flare" };
  frame.view = { layer: "flares" };
  frame.show = () => {};
  frame.store = {
    state: () => state,
    select(_, id) { selected.push(id); state = { ...state, id, status: "selected" }; },
  };
  const target = { postMessage() {} };
  frame.connect(target);
  frame.connect(target);
  assert.equal(ports[0].closed, true);
  ports[1].onmessage({ data: { type: "select", scope: "data-1", id: "new" } });
  // A queued task can still invoke the detached handler after close().
  ports[0].onmessage({ data: { type: "select", scope: "data-1", id: "old" } });
  assert.deepEqual(selected, ["new"]);
});

test("marks in custom markup show the selection, and a pick on one publishes it", () => {
  const { registered, observers } = setup();
  const marks = new (registered.get("ci-marks"))(), handlers = {}, picked = [];
  const mark = id => {
    const attributes = {};
    return {
      dataset: { ciId: id }, attributes,
      hasAttribute: name => name in attributes,
      setAttribute(name, value) { attributes[name] = value; },
      closest() { return this; },
    };
  };
  let shown = [mark("a"), mark("b")];
  const note = {}, slot = {};
  let drawn = false;
  marks.shadowRoot = {};
  marks.$ = selector => selector === ".trouble" || selector === ".unavailable" ? note : drawn ? slot : null;
  marks.content = () => { drawn = true; };
  marks.addEventListener = (type, handler) => { handlers[type] = handler; };
  marks.querySelectorAll = () => shown;
  let state = { name: "event", id: "b", status: "selected" };
  marks.store = { state: () => state, select: (_, id) => picked.push(id) };
  marks.draw();
  marks.show(state);
  assert.deepEqual(shown.map(m => m.attributes["aria-pressed"]), ["false", "true"]);
  assert.equal(shown[0].attributes.tabindex, "0");
  const press = (type, target, key) => handlers[type]({ type, key, target, preventDefault() {} });
  press("click", shown[0]);
  press("keydown", shown[1], "Enter"); // the selected record again clears it
  press("keydown", shown[0], "Tab");
  assert.deepEqual(picked, ["a", null]);
  // Python drew the chart again.
  shown = [mark("b")];
  marks.show(state);
  assert.equal(shown[0].attributes["aria-pressed"], "true");
  assert.equal(observers.length, 0);
});

test("the study theme releases removed Marimo shadow roots while retaining mounted controls", () => {
  const { registered, observers } = setup();
  let controls;
  const study = { querySelectorAll: () => controls };
  const control = () => {
    const element = { isConnected: true, localName: "marimo-dropdown", closest: () => study };
    element.shadowRoot = { host: element, adoptedStyleSheets: [] };
    return element;
  };
  const old = control(), kept = control();
  controls = [old, kept];
  const theme = new (registered.get("ci-theme"))();
  theme.closest = () => study;
  theme.querySelector = () => ({ textContent: ":host { color: white; }" });
  theme.isConnected = true;
  theme.connectedCallback();
  assert.equal(theme.roots.size, 2);
  assert.equal(old.shadowRoot.adoptedStyleSheets.length, 1);
  old.isConnected = false;
  controls = [kept];
  observers[0].callback();
  assert.equal(theme.roots.size, 1);
  assert.equal(old.shadowRoot.adoptedStyleSheets.length, 0);
  assert.equal(kept.shadowRoot.adoptedStyleSheets.length, 1);
  theme.disconnectedCallback();
  assert.equal(kept.shadowRoot.adoptedStyleSheets.length, 0);
});
