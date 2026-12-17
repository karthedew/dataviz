const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

function picker() {
  const events = {};
  const ui = {};
  const document = {
    querySelector: () => ({ style: { setProperty() {} } }),
    addEventListener(name, fn) { events[name] = fn; },
    removeEventListener(name, fn) { if (events[name] === fn) delete events[name]; },
  };
  const context = vm.createContext({
    document, URLSearchParams, location: { search: "" }, matchMedia: () => ({ matches: true }),
    // Load the shared script with a minimal standalone chart, then mount a picker.
    initial: { kind: "timeseries", source: { variable: "Test" } },
    pages: null, textures: {}, chartView() {},
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/dataviz/assets/app.js"), "utf8"), context);
  const input = { focus() { ui.focus = this; } };
  const trigger = {
    ...input, contains: (el) => el === trigger,
    setAttribute(key, value) { this[key] = value; },
  };
  const names = [...Array.from({ length: 100 }, (_, i) => "Topic " + i), "Space weather", "Weather"];
  const links = names.map((textContent) => ({
    ...input, textContent, click() { ui.destination = textContent; },
  }));
  const status = {};
  const panel = {
    hidden: true,
    querySelector: (s) => ({ input, "[role=status]": status, "#notebook-results": {} })[s],
    querySelectorAll: () => links,
    contains: (el) => el === input || links.includes(el),
  };
  const nav = { querySelector: (s) => ({ button: trigger, "#notebook-picker": panel })[s] };
  const dispose = context.bindNotebookPicker(nav);
  const key = (key) => nav.onkeydown({ key, target: ui.focus, preventDefault() {} });
  const filter = (name) => { input.value = name; input.oninput(); };
  return { ui, events, panel, input, status, links, trigger, key, filter, dispose };
}

test("a large notebook list filters titles and skips hidden links on the keyboard", () => {
  const { ui, trigger, key, filter, links, status, input } = picker();
  trigger.onclick();
  assert.equal(ui.focus, input);
  filter("weather");
  key("ArrowDown");
  assert.equal(ui.focus, links.at(-2));
  key("ArrowDown");
  assert.equal(ui.focus, links.at(-1));
  key("ArrowDown");
  assert.equal(ui.focus, input);
  filter("unknown");
  key("Enter");
  assert.equal(ui.destination, undefined);
  assert.match(status.textContent, /No matching/);
  filter("  WEA  space ");
  key("Enter");
  assert.equal(ui.destination, "Space weather");
  assert.equal(status.textContent, "");
});

test("Escape restores focus, outside interactions dismiss, and unmount drops listeners", () => {
  const { ui, events, panel, trigger, input, key, filter, dispose } = picker();
  trigger.onclick();
  filter("Topic 97");
  key("Escape");
  assert.equal(ui.focus, trigger);
  assert.equal(trigger["aria-expanded"], "false");
  key("ArrowDown");
  assert.equal(input.value, "");
  events.pointerdown({ target: input });
  assert.equal(panel.hidden, false);
  events.pointerdown({ target: {} });
  assert.equal(panel.hidden, true);
  trigger.onclick();
  events.focusin({ target: {} });
  assert.equal(panel.hidden, true);
  trigger.onclick();
  dispose();
  assert.deepEqual(events, {});
});
