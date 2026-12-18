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
    ...input, textContent, dataset: textContent === "Space weather"
      ? { category:"Solar", terms:"XRS Solar flares" } : { category:"Atmosphere" }, click() { ui.destination = textContent; },
  }));
  const categories = { querySelectorAll: () => [] };
  const category = value => categories.onclick({ target: { closest: () => ({dataset:{category:value}}) } });
  const status = {};
  const panel = {
    hidden: true,
    querySelector: (s) => ({ input, "#categories": categories, "[role=status]": status, "#notebook-results": {} })[s],
    querySelectorAll: () => links,
    contains: (el) => el === input || links.includes(el),
  };
  const nav = { querySelector: (s) => ({ button: trigger, "#notebook-picker": panel })[s] };
  const dispose = context.bindNotebookPicker(nav);
  const key = (key) => nav.onkeydown({ key, target: ui.focus, preventDefault() {}, stopPropagation() {} });
  const filter = (name) => { input.value = name; input.oninput(); };
  return { ui, events, panel, input, status, links, trigger, key, filter, category, dispose };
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

test("catalog search includes instrument and event metadata and composes with a category", () => {
  const { trigger, links, filter, category, status } = picker();
  trigger.onclick();
  filter("xrs flare");
  assert.deepEqual(links.filter(l => !l.hidden).map(l => l.textContent), ["Space weather"]);
  category("Atmosphere");
  assert.match(status.textContent, /No matching/);
  category("Solar");
  assert.equal(links.at(-2).hidden, false);
  trigger.onclick();
  trigger.onclick();
  assert.ok(links.every(l => !l.hidden));
});

test("the title is the single home link and the responsive menu contains one shared action set", () => {
  const context = vm.createContext({esc: String, icon: () => "", btn: id => '<button id="' + id + '"></button>'});
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/dataviz/assets/navigation.js"), "utf8"), context);
  const link = (key, text) => '<a href="/' + key + '">' + text + '</a>';
  const html = context.insightsHeader({studies:{}, kind:"overview",analysisUrl:"/analysis/"}, {link,camera:true});
  assert.equal(html.match(/href="\/"/g).length, 1);
  assert.match(html, /Constellation <b>Insights/);
  assert.match(html, /popovertarget="toolbar-items"/);
  assert.equal(html.match(/id="clear-view"/g).length, 1);
  assert.doesNotMatch(html, /id="bodies-toggle"/);
  const overview = context.insightsHeader({studies:{}, kind:"overview"}, {link, bodies:true});
  assert.match(overview, /<header>\s*<button id="bodies-toggle".*\s*<a href="\/"/);
});

test("an older history service and page shell still allow loading a published week", async () => {
  const end = "2026-12-17T22:00:00Z";
  const nodes = {
    "#week-status": { classList: { toggle() {} } }, "#calendar": {},
    "#week-choices": { isConnected: true }, "#week-pick": { value: "saved" }, "#week-open": {},
  };
  let destination;
  const context = vm.createContext({
    $: key => nodes[key], URL, dateLabel: String, esc: String, number: String,
    location: { href: "http://localhost/weather/", assign: url => { destination = url; } },
    fetch: async () => ({ ok: true, json: async () => ({ weeks: { [end]: "saved" }, sources: [] }) }),
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/dataviz/assets/navigation.js"), "utf8"), context);
  context.bindWeeks({ publication: { end, published: end }, analysisUrl: "/analysis/" }, () => {});
  await nodes["#calendar"].onclick();
  assert.doesNotMatch(nodes["#week-choices"].textContent || "", /Could not load history/);
  nodes["#week-open"].onclick();
  assert.equal(destination.searchParams.get("snapshot"), "saved");
});

function bodiesSidebar() {
  const document = {
    addEventListener(type, callback) { this[type] = callback; },
    removeEventListener(type) { delete this[type]; },
  };
  const classes = new Set();
  const root = {
    matches: () => classes.has("unobstructed") || classes.has("present"),
    classList: { toggle(name, on) { on ? classes.add(name) : classes.delete(name); } },
  };
  const button = () => ({
    contains(target) { return target === this; },
    focus() { document.activeElement = this; },
    setAttribute(key, value) { this[key] = value; },
  });
  const toggle = button(), craft = button(), panel = { ...button(), id: "panel" }, workspace = {};
  const nodes = { "#workspace": workspace, "#bodies-toggle": toggle, "button#craft-name": craft, "#panel": panel };
  let timer;
  const context = vm.createContext({
    document, root, $: selector => nodes[selector], icon: String, matchMedia: () => ({ matches: true }),
    setTimeout(fn) { timer = fn; }, clearTimeout() { timer = null; },
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/dataviz/assets/navigation.js"), "utf8"), context);
  const sidebar = context.bindBodiesSidebar();
  sidebar.pin(false);
  const move = (clientX, target = workspace, buttons = 0) =>
    workspace.onpointermove({ pointerType:"mouse", clientX, target, buttons });
  return { ...sidebar, toggle, panel, craft, workspace, classes, document, move, flush: () => timer?.() };
}

test("edge or toolbar hover previews bodies without docking, and a click pins until dismissed", () => {
  const { move, flush, toggle, classes, craft, panel, workspace, document } = bodiesSidebar();
  move(4);
  assert.equal(panel.inert, true);
  flush();
  assert.ok(classes.has("bodies-open"));
  assert.ok(!classes.has("bodies-pinned"));
  assert.equal(craft["aria-expanded"], "true");
  move(500);
  flush();
  assert.ok(panel.inert);
  toggle.onpointerenter({ pointerType: "mouse" });
  flush();
  toggle.onpointerleave();
  move(150, panel);
  flush();
  assert.ok(!panel.inert);
  toggle.onclick();
  workspace.onpointerleave();
  flush();
  assert.ok(classes.has("bodies-pinned"));
  panel.focus();
  document.keydown({ key: "Escape", target: panel });
  assert.equal(document.activeElement, toggle);
  assert.equal(toggle["aria-expanded"], "false");
  assert.ok(panel.inert);
  craft.onclick();
  assert.ok(classes.has("bodies-pinned"));
  toggle.onclick();
  assert.ok(!classes.has("bodies-open"));
});

test("drags, touch, brief crossings, hidden controls and unmount cannot trigger a hover preview", () => {
  const { move, flush, toggle, panel, workspace, document, classes, sync, destroy } = bodiesSidebar();
  move(4, workspace, 1);
  toggle.onpointerenter({ pointerType: "touch" });
  flush();
  assert.ok(panel.inert);
  move(3);
  move(100);
  flush();
  assert.ok(panel.inert);
  toggle.onclick();
  classes.add("unobstructed");
  sync();
  move(2);
  flush();
  assert.ok(toggle.hidden && panel.inert);
  classes.clear();
  sync();
  assert.ok(!panel.inert);
  toggle.onclick();
  move(4);
  destroy();
  flush();
  assert.ok(panel.inert);
  assert.equal(document.keydown, undefined);
});

test("one Settings popover adapts to a shared map's available layers and satellites", () => {
  const context = vm.createContext({ icon: () => "", btn: () => "" });
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/dataviz/assets/navigation.js"), "utf8"), context);
  const replay = { layers:[{}], controls:() => "<div>Trailing window</div>" };
  const overview = context.mapSettings({ replay, lighting:true, clouds:true, orbits:{} });
  assert.match(overview, /popovertarget="map-settings"/);
  for (const id of ["toggle-layers","sunlight","clouds","height-mode"]) {
    assert.equal(overview.split('id="' + id + '"').length, 2);
  }
  const study = context.mapSettings({ clouds:false, lighting:true });
  assert.doesNotMatch(study, /height-mode|toggle-layers/);
  assert.match(study, /id="clouds" role="switch" aria-checked="false"/);
});

test("Layers and Sunlight replace the menu in place, and reopening starts on Settings", () => {
  const nodes = {};
  const $ = selector => nodes[selector] ??= {
    focus() { nodes.focus = this; },
    setAttribute(key, value) { this[key] = value; },
    getBoundingClientRect() { return {right:380, bottom:112}; },
  };
  const menu = $("#map-settings");
  const home = $("#settings-home"), layers = $("#layer-picker"), light = $("#solar-location");
  menu.children = [home, layers, light];
  const context = vm.createContext({ $, innerHeight:740, innerWidth:390 });
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/dataviz/assets/navigation.js"), "utf8"), context);
  menu.style = {};
  let redraws = 0;
  context.bindMapSettings(() => redraws++);
  const open = () => menu.onbeforetoggle({ newState:"open" });
  open();
  assert.equal(menu.style.right, "10px");
  assert.equal(home.hidden, false);
  $("#toggle-layers").onclick();
  assert.equal(layers.hidden, false);
  assert.equal(light.hidden, true);
  $("#back-layers").onclick();
  assert.equal(nodes.focus, $("#toggle-layers"));
  $("#sunlight").onclick();
  assert.equal(light.hidden, false);
  assert.equal(layers.hidden, true);
  assert.equal(redraws, 2);
  menu.onbeforetoggle({ newState:"closed" });
  open();
  assert.equal(home.hidden, false);
  assert.equal(light.hidden, true);
});

test("readings show words, units and numbers of any size", () => {
  const context = vm.createContext({
    esc: String, icon: () => "", dateLabel: () => "Dec 17 · 15:00",
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/dataviz/assets/navigation.js"), "utf8"), context);
  const shown = (reading) => {
    const html = context.operationalReadings([{ metric: "Test", register: "", unit: "1", ...reading }], "Title");
    return html.match(/<strong>(.*)<\/strong>/)[1];
  };
  assert.equal(shown({ text: "No eclipse", value: null, unit: "" }), "No eclipse");
  assert.equal(shown({ value: 14.683266, unit: "°C" }), "14.68 °C");
  assert.equal(shown({ value: 1777, unit: "counts" }), "1,777 counts");
  assert.equal(shown({ value: 0, unit: "min" }), "0 min");
  assert.equal(shown({ value: 0.16, unit: "h" }), "10 min");
  assert.equal(shown({ value: 111.2, unit: "h" }), "111.2 h");
  assert.equal(shown({ value: 0.99975, register: "planck_bc2" }), "0.99975");
  assert.equal(shown({ value: 10860.4, register: "planck_fk1" }), "10,860.4");
  assert.equal(
    shown({ value: 0.0014899, register: "kappa0", unit: "(W m-2 um-1)-1" }),
    "0.0014899 (W m<sup>-2</sup> µm<sup>-1</sup>)<sup>-1</sup>",
  );
  assert.equal(shown({ value: -1.2345e-8, unit: "A" }), "-1.23 × 10<sup>-8</sup> A");
  assert.equal(shown({ value: 2.5e9, unit: "counts" }), "2.5 × 10<sup>9</sup> counts");
});

test("an instrument separates its health from its calibration registers", () => {
  const context = vm.createContext({ esc: String, icon: () => "", dateLabel: () => "Dec 17 · 15:00" });
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/dataviz/assets/navigation.js"), "utf8"), context);
  const reading = { metric: "Focal plane temperature", register: "", value: 60.4, unit: "K", time: "2026-12-17T15:00:00Z" };
  const register = { ...reading, metric: "Planck coefficient", register: "planck_fk2" };
  const list = (calibration) => context.instrumentList([{ code: "ABI", name: "Imager", calibration }]);
  assert.match(list([register, reading]), /State of health<\/h3>[^]*Focal plane[^]*Calibration<\/h3>[^]*planck_fk2/);
  assert.doesNotMatch(list([register]), /State of health/);
  assert.doesNotMatch(list([]), /readback/);
  assert.doesNotMatch(list(undefined), /readback|undefined/);
});
