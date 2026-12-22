const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const asset = name => fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets", name), "utf8");
const origin = "http://localhost";
const settle = () => new Promise(done => setImmediate(done));

function application(pathname = "/p/overview/", { scripts, query = "?window=6h", storage, overview } = {}) {
  const entry = (page, title, url, more = {}) => ({
    textContent: title, dataset: { page, src: `/notebooks/${page}/?ci_window=6h`, ...more },
    // Relative links inside an inert template have no resolved pathname.
    getAttribute: () => url + "?window=6h",
  });
  const menus = {
    "nav[data-menu=pages] a": [
      entry("fleet", "Satellite fleet", "/p/fleet/", { toolbarIcon: "satellite" }),
      entry("aurora", "Aurora", "/p/aurora/", { views: "sky storm-models" }),
    ],
    "nav[data-menu=satellites] a": [entry("soh/60133", "GOES-19", "/soh/60133/")],
  };
  const header = { cloneNode: () => ({ header: "GOES-19" }) };
  const controls = { outerHTML: "<div>Window</div>", querySelectorAll: () => [] };
  const home = "/p/overview/?window=6h";
  const template = {
    dataset: { home, title: "Research", window: "6h", token: "secret" },
    content: {
      querySelector: selector => selector === "#ci-controls" ? controls : selector.includes("60133") ? header : null,
      querySelectorAll: selector => menus[selector],
    },
  };
  const location = new URL(pathname + query, origin);
  const events = {}, log = [], frames = [], requested = [];
  const listen = (name, handler) => { events[name] = handler; };
  const element = name => {
    const self = {
      name, children: [], hidden: false, setAttribute() {}, removeAttribute() {}, after() {}, before() {}, remove() {},
      append() {}, replaceChildren(...children) { self.children = children; },
      querySelector: () => self.button ??= {},
    };
    if (name === "iframe") { frames.push(self); self.contentWindow = { postMessage() {} }; self.contentWindow.parent = self.contentWindow; }
    return self;
  };
  const made = {};
  const context = vm.createContext({
    initial: { studies: { fire: { title: "Fire" } } },
    location, URL, URLSearchParams,
    window: { addEventListener: listen },
    root: { addEventListener: listen, classList: { toggle(_, on) { context.notebookOpen = on; } } },
    history: {
      state: null,
      pushState(_, __, url) { location.href = url; },
      replaceState(_, __, url) { location.href = new URL(url, origin).href; },
    },
    document: {
      title: "", body: { append(notice) { made.notice = notice; } },
      head: { append(script) { requested.push(script); } },
      getElementById: () => template, querySelectorAll: () => [], querySelector: () => null,
      createComment: () => ({}), createElement: name => made[name] = element(name),
    },
    $: selector => selector === "dialog[open]" ? null : { after() {}, before() {}, append() {} },
    icon: name => name, esc: String,
    ...(storage && { sessionStorage: storage }),
  });
  if (scripts) vm.runInContext(`const globeScripts = ${JSON.stringify(scripts)}`, context);
  for (const name of ["host.js", "notebooks.js"]) vm.runInContext(asset(name), context);
  const app = context.initial.application;
  app.mount(overview ?? { suspend: () => log.push("suspend"), resume: () => log.push("resume") });
  function click(href, metaKey = false) {
    let prevented = false;
    const target = { closest: () => ({ href: new URL(href, location).href }) };
    events.click({ target, metaKey, button: 0, preventDefault() { prevented = true; } });
    return prevented;
  }
  const { main, nav } = made;
  return {
    app, context, location, events, click, home, log, frames, requested, made, main, views: nav,
    shown: () => main.children.at(-1),
    back(address) { location.href = new URL(address, origin).href; events.popstate(); },
    say: (type, fields) => events.message({
      data: { v: 1, token: "secret", type, ...fields }, origin: "null", source: main.children.at(-1).contentWindow,
    }),
  };
}

test("the menu and shortcuts use only manifest routes", () => {
  const { app, main, context } = application();
  assert.equal(main.hidden, true);
  assert.equal(context.notebookOpen, false);
  assert.equal(app.active(), undefined);
  assert.deepEqual(Object.keys(app.pages), ["fleet", "aurora"]);
  assert.match(app.shortcuts(), /href="\/p\/fleet\/\?window=6h".*Satellite fleet/);
  assert.doesNotMatch(app.shortcuts(), /Aurora/);
  assert.equal(app.link("fire", "Open fire", "study-link"), "");
  assert.equal(app.link("fire", "Fire"), "Fire");
  assert.match(app.link("", "Home"), /href="\/p\/overview\/\?window=6h"/);
  assert.equal(app.health("60133"), "/soh/60133/?window=6h");
  assert.equal(app.health("1"), "");
});

test("deep links, tab-local navigation and Back replace only the active frame", async () => {
  const { app, main, location, shown, back, click, home, log } = application("/p/fleet/");
  const first = shown();
  assert.equal(first.src, "/notebooks/fleet/?ci_window=6h&_ci_host=secret");
  click(app.pages.fleet.url);
  assert.equal(click(app.pages.aurora.url, true), false);
  assert.equal(shown(), first);
  click(app.pages.aurora.url);
  assert.equal(location.pathname, "/p/aurora/");
  assert.equal(shown().src, "/notebooks/aurora/?ci_window=6h&_ci_host=secret");
  back("/p/fleet/?window=6h");
  assert.equal(shown().title, "Satellite fleet");
  assert.deepEqual(log, []);
  click(home);
  await settle();
  assert.equal(main.hidden, true);
  assert.equal(shown(), undefined);
  click(app.pages.fleet.url);
  assert.deepEqual(log, ["resume", "suspend"]);
});

test("views have addresses of their own in one selector", () => {
  const { app, views, shown, click, location } = application("/p/aurora/storm-models/");
  assert.equal(app.active(), app.pages.aurora);
  assert.equal(shown().src, "/notebooks/aurora/storm-models/?ci_window=6h&_ci_host=secret");
  assert.match(views.innerHTML, /href="\/p\/aurora\/\?window=6h" data-view="sky">Sky</);
  assert.match(views.innerHTML, /data-view="storm-models" aria-current="page">Storm models</);
  click("/p/aurora/?window=6h");
  assert.equal(shown().src, "/notebooks/aurora/?ci_window=6h&_ci_host=secret");
  click(app.pages.fleet.url);
  assert.equal(views.hidden, true);
  assert.equal(click("/p/aurora/nope/"), false);
  assert.equal(location.pathname, "/p/fleet/");
});

test("a satellite page has its header above the frame", () => {
  const { main, context, views } = application("/soh/60133/");
  assert.deepEqual(main.children.map(child => child.header ?? child.src), [
    "GOES-19", "/notebooks/soh/60133/?ci_window=6h&_ci_host=secret",
  ]);
  assert.equal(context.document.title, "Research · GOES-19 · State of Health");
  assert.equal(views.hidden, true);
});

test("a selection stays with its study through another one and Back", () => {
  const { app, location, shown, say, click, back, views, frames } = application("/p/aurora/");
  say("ci.host.hello", { names: ["flare"] });
  const frame = shown();
  say("ci.share", { values: { flare: "f2", "flare.v": "r1" } });
  assert.equal(location.search, "?window=6h&sel.flare=f2&sel.flare.v=r1");
  assert.match(views.innerHTML, /storm-models\/\?window=6h&sel\.flare=f2&sel\.flare\.v=r1/);
  const selected = location.href;
  click(selected);
  assert.equal(shown(), frame); // Sharing doesn't reload the notebook.
  assert.equal(frames.length, 1);
  click(app.pages.fleet.url);
  assert.equal(location.search, "?window=6h");
  assert.equal(shown().src, "/notebooks/fleet/?ci_window=6h&_ci_host=secret");
  back(selected);
  assert.equal(shown().src, "/notebooks/aurora/?ci_window=6h&sel.flare=f2&sel.flare.v=r1&_ci_host=secret");
});

test("only the first frame after a new time range says its selections are carried over", () => {
  const query = "?window=6h&sel.flare=f2&sel.flare.v=r1";
  const storage = tabStorage();
  storage.removeItem = key => delete storage.items[key];
  storage.setItem("ci.carried.1", JSON.stringify({ pathname: "/p/aurora/", shared: '[["sel.flare","f2"],["sel.flare.v","r1"]]' }));
  const { shown, click, location } = application("/p/aurora/", { storage, query });
  assert.equal(shown().src, "/notebooks/aurora/?ci_window=6h&sel.flare=f2&sel.flare.v=r1&_ci_host=secret&_ci_carried=1");
  assert.equal(storage.items["ci.carried.1"], undefined);
  assert.equal(location.search, query);
  click("/p/aurora/storm-models/" + query);
  assert.equal(shown().src, "/notebooks/aurora/storm-models/?ci_window=6h&sel.flare=f2&sel.flare.v=r1&_ci_host=secret");
});

test("a notebook opens another view of its own study", () => {
  const { location, say } = application("/p/aurora/");
  say("ci.view.open", { view: "nope", values: {} });
  assert.equal(location.pathname, "/p/aurora/");
  say("ci.view.open", { view: "storm-models", values: { model: "base" } });
  assert.equal(location.pathname + location.search, "/p/aurora/storm-models/?window=6h&sel.model=base");
});

test("globe engines load in order, once, when the Overview first shows", async () => {
  const { app, requested, click, log, home, made } = application("/p/fleet/", { scripts: ["a.js", "b.js"] });
  await settle();
  assert.equal(requested.length, 0);
  click(home);
  assert.deepEqual(requested.map(s => s.src), ["a.js"]);
  requested[0].onload();
  await settle();
  assert.deepEqual(requested.map(s => s.src), ["a.js", "b.js"]);
  requested[1].onerror();
  await settle();
  assert.match(made.notice.innerHTML, /The globe could not load\./);
  assert.deepEqual(log, []);
  made.notice.querySelector("button").onclick();
  await settle();
  assert.deepEqual(requested.map(s => s.src), ["a.js", "b.js", "b.js"]);
  requested[2].onload();
  await app.load();
  await settle();
  assert.equal(requested.length, 3);
  assert.deepEqual(log, ["resume"]);
});

test("the Overview stays asleep when its engines arrive after a notebook opened", async () => {
  const { app, requested, click, log, home } = application("/p/fleet/", { scripts: ["a.js"] });
  click(home);
  click(app.pages.fleet.url);
  requested[0].onload();
  await app.load();
  await settle();
  assert.deepEqual(log, []);
});

// Objects made inside the page's context, compared as data.
const plain = value => JSON.parse(JSON.stringify(value));

// sessionStorage as one tab has it.
function tabStorage(saved) {
  const items = saved ? { "ci.atlas.tab.1": JSON.stringify(saved) } : {};
  return { items, getItem: key => items[key] ?? null, setItem(key, value) { items[key] = String(value); } };
}

function overviewHandle(log, query = "") {
  const camera = { view: "globe", lat: -17, lon: -65, zoom: 6.9, time: 1797344400000, hours: 6, visible: { flashes: false } };
  return {
    camera, query: new URLSearchParams(query),
    restore: state => log.push(["restore", state ?? null]),
    resume: state => log.push(["resume", state ?? null]),
    suspend: () => log.push(["suspend"]),
    capture: () => camera,
    place: () => ({ lat: camera.lat, lon: camera.lon, zoom: camera.zoom, time: camera.time }),
  };
}

test("the Overview keeps its place in the tab and hands it once to the notebook it opens", async () => {
  const saved = { view: "tiles", lat: 40, lon: 10, zoom: 4, time: 5, hours: 3, visible: {} };
  const storage = tabStorage({ overview: saved, handoff: null, views: { "fleet/map": { lat: 1 } } });
  const log = [], handle = overviewHandle(log);
  const { app, click, home, events } = application("/p/overview/", { storage, overview: handle });
  const tab = () => JSON.parse(storage.items["ci.atlas.tab.1"]);
  // A reload or a calendar change opens at the saved Overview.
  assert.deepEqual(plain(log), [["restore", saved]]);
  events.pagehide();
  assert.deepEqual(tab().overview, handle.camera);
  click(app.pages.fleet.url);
  await settle();
  const { handoff } = tab();
  assert.match(handoff.id, /^\w+$/);
  assert.deepEqual({ ...handoff, id: null }, { id: null, address: "fleet", lat: -17, lon: -65, zoom: 6.9, time: 1797344400000 });
  assert.deepEqual(tab().views, { "fleet/map": { lat: 1 } });
  assert.deepEqual(log.at(-1), ["suspend"]);
  // From one notebook to another there is no new place to hand over.
  click(app.pages.aurora.url);
  await settle();
  assert.equal(tab().handoff.id, handoff.id);
  // Returning wakes the same Overview where it was left.
  click(home);
  await settle();
  assert.deepEqual(plain(log.at(-1)), ["resume", handle.camera]);
});

test("a place, satellite or time in the address wins over the saved Overview", async () => {
  for (const query of ["?lat=1&lon=2", "?sat=60133", "?body=YSSY", "?t=2026-12-15T10:30Z", "?now=1"]) {
    const storage = tabStorage({ overview: { view: "globe", lat: 40, lon: 10 }, handoff: null, views: {} });
    const log = [], handle = overviewHandle(log, query);
    const { app, click, home } = application("/p/overview/", { storage, overview: handle, query });
    assert.deepEqual(log, [], query);
    click(app.pages.fleet.url);
    click(home);
    await settle();
    assert.deepEqual(log.at(-1), ["resume", null], query);
  }
});

test("a notebook address opens no Overview, and the first visit to it builds the saved one", async () => {
  const saved = { view: "globe", lat: 40, lon: 10, zoom: 3, time: null, hours: 6, visible: {} };
  const storage = tabStorage({ overview: saved, handoff: null, views: {} });
  const log = [], handle = overviewHandle(log);
  const { click, home } = application("/p/fleet/", { storage, overview: handle });
  assert.deepEqual(log, []);
  // Leaving a notebook that the tab opened directly writes no Overview.
  click(home);
  await settle();
  assert.deepEqual(plain(log), [["resume", saved]]);
});
