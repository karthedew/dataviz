const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

function components(overrides = {}) {
  const context = vm.createContext({
    URLSearchParams, esc:String, icon:() => "", number:String, dateLabel:String,
    btn:(id, label) => `<button id="${id}" aria-label="${label}"></button>`,
    clamp:(value, min, max) => Math.max(min, Math.min(max, value)),
    ...overrides,
  });
  for (const file of ["replay", "science", "storms", "study-plots"]) {
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets", file + ".js"), "utf8"), context);
  }
  return context;
}

function readQuery(url, exported) {
  return new URLSearchParams(exported ? url.hash.split("?")[1] : url.search);
}

function explorer(context, query, exported = false, events = true) {
  const link = (kind, label, cls, search) =>
    `<a class="${cls}" href="${exported ? "#" + kind : "/" + kind + "/"}${search}">${label}</a>`;
  const html = context.lightningExplorer({link, query, events});
  const links = [...html.matchAll(/<a ([^>]+)>([^<]+)<\/a>/g)].map(([, attrs, text]) => {
    const link = new URL(attrs.match(/href="([^"]+)"/)[1], "http://localhost/export.html");
    link.className = attrs.match(/class="([^"]+)"/)[1];
    link.tab = attrs.match(/data-lightning-tab="([^"]+)"/)[1];
    link.current = attrs.includes('aria-current="page"');
    link.text = text;
    return link;
  });
  return {html, links};
}

test("legacy lightning replay and story queries resolve within Observations on served and exported pages", () => {
  const context = components();
  for (const exported of [false, true]) {
    const base = exported ? "http://localhost/export.html#lightning?" : "http://localhost/lightning/?";
    const query = readQuery(new URL(base + "view=storm&storm=west&product=clusters%402&snapshot=saved&poll=60"), exported);
    const canonical = context.lightningQuery(query, "observations");
    assert.deepEqual(Object.fromEntries(canonical), {
      view:"observations", storm:"west", product:"clusters@2", snapshot:"saved", poll:"60", tab:"events",
    });
    assert.equal(query.get("view"), "storm");
    const story = context.lightningQuery(readQuery(new URL(base + "view=story&chapter=3&story=3.1&tab=events&storm=west&product=clusters%402&snapshot=saved"), exported));
    assert.deepEqual(Object.fromEntries(story), {view:"observations", snapshot:"saved"});
  }
});

test("legacy storm-only links survive a notebook default while explicit Measurements and report views remain deliberate", () => {
  const context = components();
  const legacy = context.lightningQuery(new URLSearchParams("storm=west&snapshot=saved"), "observations");
  assert.equal(legacy.get("view"), "observations");
  assert.equal(legacy.get("tab"), "events");
  const measurements = context.lightningQuery(new URLSearchParams("tab=measurements&storm=west"), "observations");
  assert.equal(measurements.get("tab"), "measurements");
  const report = new URLSearchParams("view=bulletin&tab=events&storm=west");
  assert.equal(context.lightningQuery(report, "observations").toString(), report.toString());
});

test("explorer tabs preserve the publication but keep measurements and event selection separate", () => {
  const context = components();
  for (const exported of [false, true]) {
    const query = new URLSearchParams("view=observations&tab=events&storm=west&product=clusters%402&min=4&row=2&play=1&story=1.1&chapter=1&snapshot=saved&poll=60");
    const {html, links} = explorer(context, query, exported);
    assert.match(html, /Lightning explorer/);
    assert.deepEqual(links.map(link => link.text), ["Measurements", "Events"]);
    for (const link of links) {
      const params = readQuery(link, exported);
      assert.equal(params.get("view"), "observations");
      assert.equal(params.get("tab"), link.tab);
      assert.equal(params.get("snapshot"), "saved");
      assert.equal(params.get("poll"), "60");
      assert.equal(link.current, link.tab === "events");
      assert.ok(!link.className.split(" ").includes("view-link"));
      for (const key of ["play", "story", "chapter"]) assert.ok(!params.has(key));
    }
    const measurements = readQuery(links[0], exported), events = readQuery(links[1], exported);
    assert.equal(measurements.get("min"), "4");
    for (const key of ["storm", "product"]) assert.ok(!measurements.has(key));
    assert.equal(events.get("storm"), "west");
    assert.equal(events.get("product"), "clusters@2");
    for (const key of ["min", "row"]) assert.ok(!events.has(key));
  }
});

test("updating report selection leaves the native Measurements destination intact", () => {
  for (const exported of [false, true]) {
    let links = [];
    const context = components({document:{querySelectorAll:selector => links.filter(link =>
      selector.split(", ").some(part => part === "#" + link.id || part === "a.view-link" && link.className?.split(" ").includes("view-link")))}});
    const tabs = explorer(context, new URLSearchParams("tab=events&storm=west&product=clusters%402"), exported).links;
    const report = new URL(exported ? "http://localhost/export.html#lightning?view=bulletin&tab=events" : "http://localhost/lightning/?view=bulletin&tab=events");
    report.className = "view-link";
    links = [...tabs, report];
    const before = tabs.map(link => link.href);
    context.setAnalysisParameter("storm", "east");
    context.setAnalysisParameter("product", "clusters@3");
    assert.deepEqual(tabs.map(link => link.href), before);
    assert.equal(readQuery(report, exported).get("storm"), "east");
    assert.equal(readQuery(report, exported).get("product"), "clusters@3");
  }
});

const start = Date.parse("2026-12-11T00:00Z");
function region(id) {
  return {id, title:id, center:[30,-90], start:new Date(start).toISOString(), end:new Date(start + 300000).toISOString(),
    rows:[30000,90000,150000].map((offset, index) => ({time:start + offset, lat:30 + index / 10, lon:-90, value:index + 1}))};
}
const saved = {key:"", title:"Saved regions", spec:{initial:"west", speed:60, tail:5, choices:[region("west"), region("east")]}};
const product = {key:"clusters@2", title:"Clusters", spec:{initial:"derived", speed:60, tail:5, choices:[region("derived"), region("east")]}};

test("embedded Events and standalone storm layouts each contain one map and player without duplicate IDs", () => {
  const context = components();
  for (const sources of [[saved], [saved, product]]) {
    for (const embedded of [false, true]) {
      const html = context.stormLayout(sources, embedded ? {explorer:explorer(context, new URLSearchParams()).html} : {});
      const ids = [...html.matchAll(/\bid="([^"]+)"/g)].map(match => match[1]);
      assert.equal(ids.length, new Set(ids).size);
      for (const id of ["scene", "tiles", "storm-player", "time", "play"]) assert.equal(ids.filter(value => value === id).length, 1);
      for (const id of ["panel", "open", "collapse"]) assert.equal(ids.includes(id), embedded);
    }
  }
});

function player({exported, multiple, observations = true}) {
  const nodes = {};
  const $ = selector => {
    if (selector === "#storm-source" && !multiple) return null;
    return nodes[selector] ??= {dataset:{}, style:{setProperty() {}}, setAttribute(key, value) { this[key] = value; }};
  };
  let destroyed = false;
  const base = exported ? "http://localhost/export.html#lightning?" : "http://localhost/lightning/?";
  const context = components({
    $, root:{querySelectorAll:() => []}, document:{querySelectorAll:() => []},
    pages:exported ? {} : null, location:new URL(base + "view=observations&tab=events&snapshot=saved&poll=60"),
    textures:{day:""}, performance:{now:() => 0},
    requestAnimationFrame:() => 1, cancelAnimationFrame() {},
    createTiles:() => ({fitBounds() {}, draw() {}, zoomBy() {}, destroy() { destroyed = true; }}),
  });
  context.history = {state:{}, replaceState(state, title, url) { context.location = new URL(url, context.location.href); }};
  const dispose = context.mountStorm(multiple ? [saved, product] : [saved], {
    query:readQuery(context.location, exported), observations, showDialog() {}, coordinates:String,
  });
  return {nodes, context, dispose, destroyed:() => destroyed, query:() => readQuery(context.location, exported)};
}

test("changing a storm preserves canonical Events URLs even without a source picker", () => {
  for (const exported of [false, true]) {
    for (const multiple of [false, true]) {
      const mounted = player({exported, multiple});
      mounted.nodes["#region"].value = "east";
      mounted.nodes["#region"].onchange();
      assert.deepEqual(Object.fromEntries(mounted.query()), {
        view:"observations", tab:"events", snapshot:"saved", poll:"60", storm:"east",
      });
      if (exported) assert.match(mounted.context.location.hash, /^#lightning\?/);
      if (multiple) {
        mounted.nodes["#storm-source"].value = "clusters@2";
        mounted.nodes["#storm-source"].onchange();
        assert.equal(mounted.query().get("storm"), "derived");
        assert.equal(mounted.query().get("product"), "clusters@2");
        mounted.nodes["#storm-source"].value = "";
        mounted.nodes["#storm-source"].onchange();
        assert.ok(!mounted.query().has("product"));
        assert.equal(mounted.query().get("storm"), "west");
      }
      mounted.dispose();
      assert.ok(mounted.destroyed());
    }
  }
});

test("standalone storm playback retains its standalone route", () => {
  const mounted = player({exported:false, multiple:false, observations:false});
  mounted.nodes["#region"].value = "east";
  mounted.nodes["#region"].onchange();
  assert.equal(mounted.query().get("view"), "storm");
  assert.equal(mounted.query().get("storm"), "east");
  mounted.dispose();
});

test("lightning omits its finding card while keeping comparisons and findings in other studies", () => {
  const context = components();
  const finding = {question:"Sample question", answer:"Sample answer", method:"Sample method", unit:"counts", bars:[["A", 1]]};
  const rows = [{value:10, lat:30, lon:-90, time:start, label:"A", depth_km:10}];
  const lightning = context.studyPlots({kind:"lightning", rows, finding});
  assert.match(lightning, /Sample comparisons|Flash energy by solar hour/);
  assert.doesNotMatch(lightning, /class="panel finding"|Sample question/);
  for (const kind of ["weather", "fire", "earthquake"]) {
    assert.match(context.studyPlots({kind, rows, finding}), /class="panel finding"/);
  }
});

test("empty lightning selections retain the explorer, working collapse controls and cleanup", () => {
  for (const events of [false, true]) {
    const nodes = {};
    let html = "", focused, cleaned = 0;
    const element = () => ({hidden:false, style:{setProperty() {}},
      setAttribute(key, value) { this[key] = value; }, focus() { focused = this; }});
    const classes = new Set();
    const root = {...element(), classList:{
      toggle(name, on) { on ? classes.add(name) : classes.delete(name); },
      remove(...names) { names.forEach(name => classes.delete(name)); },
    }};
    Object.defineProperty(root, "innerHTML", {
      get:() => html,
      set(value) {
        html = value;
        for (const key of Object.keys(nodes)) delete nodes[key];
        for (const [, id] of value.matchAll(/\bid="([^"]+)"/g)) nodes["#" + id] = element();
        if (value.includes("lightning-tab active")) nodes[".lightning-tab.active"] = element();
      },
    });
    const media = [];
    const context = components({
      document:{querySelector:selector => selector === "#atlas" ? root : nodes[selector]},
      initial:{kind:"timeseries", source:{variable:"Test"}}, pages:null, textures:{}, icons:{},
      location:new URL("http://localhost/lightning/?" + (events ? "view=observations&tab=events" : "tab=measurements&storm=west")),
      matchMedia:() => { const query = {matches:false}; media.push(query); return query; },
      chartView() {}, cancelAnimationFrame() {}, clearInterval() {},
      insightsHeader:() => '<header><button id="info"></button><button id="fullscreen"></button></header>',
      bindHeader:() => () => cleaned++, bindClearView:() => () => cleaned++,
    });
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/reports.js"), "utf8"), context);
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/app.js"), "utf8"), context);
    const dispose = context.mountAtlas({kind:"lightning", title:"Lightning", icon:"zap", snapshot:"saved", storms:events ? undefined : saved.spec,
      studies:{lightning:{title:"Lightning", icon:"zap"}}, rows:[], source:{variable:"Flash radiant energy", unit:"fJ"}});
    assert.match(html, events ? /No storm events are available/ : /No observations in this time range/);
    assert.match(html, /data-lightning-tab="measurements"/);
    assert.match(html, /data-lightning-tab="events"/);
    assert.doesNotMatch(html, /Story|Findings|Storm replay/);
    assert.ok(!classes.has("storm"));
    assert.equal(nodes["#panel"].hidden, true);
    nodes["#open"].onclick();
    assert.equal(nodes["#panel"].hidden, false);
    assert.equal(nodes["#open"]["aria-expanded"], "true");
    nodes["#collapse"].onclick();
    assert.equal(nodes["#panel"].hidden, true);
    assert.equal(focused, nodes["#open"]);
    dispose();
    assert.equal(cleaned, 2);
    assert.equal(media.at(-1).onchange, null);
  }
});
