const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const path = require("node:path");
const vm = require("node:vm");

function components(overrides = {}) {
  const context = vm.createContext({
    URLSearchParams, number:String, icon: () => "", btn: () => "",
    dateLabel: ms => new Date(ms).toISOString(), esc: value => String(value).replaceAll("<", "&lt;"),
    ...overrides,
  });
  for (const file of ["products", "storms", "volcanology", "solar-disk", "solar-plots", "reports", "science"]) {
    const script = fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets", file + ".js"), "utf8");
    vm.runInContext(script, context);
  }
  return context;
}

const start = Date.parse("2026-12-11T00:00Z");
const source = { unit:"°C", variable:"Air temperature", agency:"NOAA", description:"Saved reports" };
const rows = [4, 2, 16, 8].map((value,i) => ({
  value, label:"Station " + i, time:start + i * 86400000,
}));
const model = {kind:"weather", title:"Weather", rows, source, snapshot:"one"};

test("reports retain UTC gaps, an inclusive threshold and original observation IDs", () => {
  const views = components();
  const data = views.reportData(model, new URLSearchParams("min=4&row=0"));
  assert.equal(data.metrics[1][0], "8 °C");
  assert.deepEqual(Array.from(data.bins, b=>b.count), [1,0,1,1]);
  assert.match(data.sections[2][1], /Station 0/);
  assert.equal(data.table[1][0][0],"Station 2");
  assert.equal(views.reportData(model, new URLSearchParams("min=20")), null);
  assert.equal(model.rows[0].value,4);
  const story = { chapters:[{bins:[{label:"Low",indices:[0,1]}]}] };
  const group = views.reportData({...model,story}, new URLSearchParams("story=1.1"));
  assert.equal(group.metrics[1][0],"3 °C");
});

test("an event product takes priority over the weekly sample and a saved storm of the same ID", () => {
  const choice = {id:"west",title:"West",rows:rows.slice(0,1)};
  const storms = {choices:[choice],source};
  const derived = {...choice,title:"Midday cluster",rows:[{...rows[0],time:start},{...rows[1],time:start+60000}]};
  const product = {name:"Clusters",version:"1",kind:"storms",key:"clusters@1",storms:{choices:[derived],source}};
  const data = components().reportData({...model,storms,products:[product]},
    new URLSearchParams("product=clusters%401&storm=west"));
  assert.equal(data.title,"Midday cluster");
  assert.deepEqual(Array.from(data.bins, b=>b.count),[1,1]);
  assert.equal(data.metrics[0][0],"2");
});

test("lightning Events remains an Observations tab and keeps the event in report and analysis links", () => {
  const lightning = {...model, kind:"lightning", title:"Lightning", icon:"zap", finding:{}, story:{}, storms:{},
    analysisUrl:"/analysis/", period:{start, end:start + 86400000}};
  for (const exported of [false, true]) {
    const links = [];
    const link = (kind, text, cls, search) => {
      const url = new URL((exported ? "#" : "/") + kind + (exported ? "" : "/") + search, "http://localhost/export.html");
      links.push({text, cls, params:new URLSearchParams(exported ? url.hash.split("?")[1] : url.search)});
      return `<a class="${cls}" href="${url}">${text}</a>`;
    };
    const query = new URLSearchParams("view=observations&tab=events&storm=west&product=clusters%402&min=4&row=1&story=1.1");
    const html = components().notebookViews(lightning, {link, query, view:"observations", storm:true, report:false});
    assert.deepEqual(links.map(l => l.text), ["Observations", "Briefing", "Bulletin"]);
    assert.equal(links[1].params.get("view"), "briefing");
    assert.match(links[0].cls, /current/);
    assert.doesNotMatch(html, /Findings|Story|Storm replay/);
    for (const {params} of links) {
      assert.equal(params.get("tab"), "events");
      assert.equal(params.get("storm"), "west");
      assert.equal(params.get("product"), "clusters@2");
      for (const key of ["min", "row", "story"]) assert.ok(!params.has(key));
    }
    const analysis = new URL(html.match(/id="analyze"[^>]+href="([^"]+)"/)[1], "http://localhost");
    assert.equal(analysis.searchParams.get("study"), "storms");
    assert.equal(analysis.searchParams.get("snapshot"), "one");
    assert.equal(analysis.searchParams.get("from"), new Date(start).toISOString());
    assert.equal(analysis.searchParams.get("tab"), "events");
    assert.equal(analysis.searchParams.get("product"), "clusters@2");
  }
});

test("lightning reports return to Events, while Measurements discards stale event selection", () => {
  const lightning = {...model, kind:"lightning", title:"Lightning", icon:"zap",
    storms:{choices:[{id:"west", title:"West event", rows:rows.slice(0,1)}], source}};
  for (const selection of ["tab=events", "storm=west&product=clusters%402"]) {
    const links = [];
    const link = (kind, text, cls, search) => { links.push({text, params:new URLSearchParams(search)}); return ""; };
    const query = new URLSearchParams("view=bulletin&" + selection);
    components().notebookViews(lightning, {link, query, view:"bulletin", storm:false, report:true});
    assert.equal(links[0].params.get("view"), "observations");
    assert.equal(links[0].params.get("tab"), "events");
    assert.equal(components().reportData(lightning, query).title, "West event");
  }
  const links = [];
  const link = (kind, text, cls, search) => { links.push(new URLSearchParams(search)); return ""; };
  const query = new URLSearchParams("view=bulletin&tab=measurements&storm=west&product=clusters%402&min=4");
  components().notebookViews(lightning, {link, query, view:"bulletin", storm:false, report:true});
  for (const params of links) {
    assert.equal(params.get("min"), "4");
    for (const key of ["storm", "product", "tab"]) assert.ok(!params.has(key));
  }
  assert.equal(components().reportData(lightning, query).title, "Lightning");
});

test("other notebooks retain their Story, Findings and specialized view navigation", () => {
  const link = (kind, text) => `<a>${text}</a>`;
  const html = components().notebookViews({...model, icon:"cloud", finding:{}, story:{}, storms:{}},
    {link, query:new URLSearchParams(), view:"observations", storm:false, report:false});
  for (const label of ["Findings", "Story", "Storm replay"]) assert.ok(html.includes(label));
});

test("volcano reports keep summit notices separate from radius-limited records", () => {
  const site = {id:"west",name:"West",fire:[{...rows[0],distance_km:5},{...rows[1],distance_km:6}],
    earthquake:[], reports:[{time:start,title:"Status update"}]};
  const volcanology = {initial:"west",choices:[site],radius:25,start,end:start+86400000,sources:[]};
  const data = components().reportData({kind:"volcanology",volcanology},new URLSearchParams("radius=5"));
  assert.deepEqual(Array.from(data.metrics, m=>m[0]),["1","0","1"]);
  assert.match(data.sections[2][1], /Status update/);
});

test("flare reports use the location and date filters and preserve the selected active region", () => {
  const solarEvents = require("../data/solar_events.json");
  const view = components();
  const target = solarEvents.events.find(e=>view.solarDiskPoint(e) && view.solarRegionFor(e,solarEvents.regions));
  const day = target.peak.slice(0,10);
  const query = new URLSearchParams({day,flare:target.id,locations:"mapped",flares:1});
  const data = view.reportData({solarEvents},query);
  const count = solarEvents.events.filter(e=>e.peak.startsWith(day) && view.solarDiskPoint(e)).length;
  assert.equal(data.bins.reduce((n,b) => n+b.count,0), count);
  assert.ok(data.sections[2][1].includes(target.region));
});

test("native, exported and analysis links update without dropping their destination", () => {
  const links = [new URL("http://localhost/weather/?view=bulletin"),
    new URL("file:///demo.html#weather?view=presentation"),new URL("http://localhost/analysis/?snapshot=one")];
  const c = components({document:{querySelectorAll:() => links}});
  c.setAnalysisParameter("min", 4);
  assert.equal(links[0].searchParams.get("view"),"bulletin");
  assert.equal(links[1].hash, "#weather?view=presentation&min=4");
  assert.equal(links[2].searchParams.get("snapshot"),"one");
  c.setAnalysisParameter("min", null);
  assert.equal(links[1].hash, "#weather?view=presentation");
  assert.ok(!links[0].searchParams.has("min"));
});

function reportHarness({ fullscreen = "supported" } = {}) {
  const controls = new Map(), listeners = new Map();
  const dispatch = (name, event) => { for (const fn of listeners.get(name) || []) fn(event); };
  const document = {
    fullscreenElement:null, activeElement:null, requests:0, exits:0,
    addEventListener(name, fn) {
      if (!listeners.has(name)) listeners.set(name, new Set());
      listeners.get(name).add(fn);
    },
    removeEventListener(name, fn) { listeners.get(name)?.delete(fn); },
    async exitFullscreen() {
      document.exits++;
      document.fullscreenElement = null;
      dispatch("fullscreenchange");
    },
  };
  function node(id) {
    const classes = new Set();
    const element = { id, style:{}, attributes:{}, hidden:false, innerHTML:"", dataset:{},
      classList:{
        toggle(key, on) { if (on) classes.add(key); else classes.delete(key); },
        contains(key) { return classes.has(key); },
        remove(key) { classes.delete(key); },
      },
      closest:() => null,
      focus() { document.activeElement = element; },
      setAttribute(key, value) { element.attributes[key] = value; },
      scrollIntoView(options) { element.scrolled = options; },
    };
    controls.set(id, element);
    return element;
  }
  const host = node("#briefing");
  for (const id of ["#slide", "#prev-slide", "#next-slide", "#slide-index", "#slide-progress", "#present-briefing", "#exit-briefing", "#print-report"]) node(id);
  const contents = Array.from({length:5}, (_, index) => {
    node(`#report-section-${index}`);
    return {...node(`#toc-${index}`), dataset:{reportSection:String(index)}};
  });
  host.querySelectorAll = () => contents;
  host.querySelector = selector => controls.get(selector) || null;
  if (fullscreen !== "unsupported") host.requestFullscreen = async () => {
    document.requests++;
    if (fullscreen === "denied") throw new Error("Fullscreen disallowed by host");
    document.fullscreenElement = host;
    dispatch("fullscreenchange");
  };
  const $ = selector => controls.get(selector) || null;
  const window = {prints:0, print() { window.prints++; }};
  const c = components({$, document, window});
  const key = (key, overrides = {}) => {
    const event = {key, target:host, preventDefault(){ this.prevented = true; }, ...overrides};
    dispatch("keydown", event);
    return event;
  };
  return {c, $, document, window, listeners, dispatch, host, key, contents};
}

test("Briefing and Bulletin use the same subset and escape user data", () => {
  const {c, $, listeners} = reportHarness();
  const query = new URLSearchParams("min=8");
  const dispose = c.mountReport(model,query,"briefing");
  assert.match($("#slide").innerHTML,/12 °C/);
  $("#next-slide").onclick();
  assert.equal($("#slide-index").textContent,"2 / 3");
  $("#next-slide").onclick();
  assert.equal($("#next-slide").disabled,true);
  dispose();
  assert.equal(listeners.get("keydown").size,0);
  c.mountReport({...model,title:"<script>"},query,"bulletin");
  assert.match($("#briefing").innerHTML,/12 °C/);
  assert.match($("#briefing").innerHTML,/&lt;script>/);
  assert.ok(!$("#briefing").innerHTML.includes("<script>"));
});

test("Briefing shortcuts clamp slides and leave native editing and activation alone", () => {
  const {c, $, key, listeners} = reportHarness();
  const dispose = c.mountReport(model, new URLSearchParams(), "briefing");
  $("#slide").scrollTop = 120;
  assert.ok(key("PageDown").prevented);
  assert.equal($("#slide").scrollTop, 0);
  assert.equal($("#slide-index").textContent, "2 / 3");
  key("End"); key("ArrowRight");
  assert.equal($("#slide-index").textContent, "3 / 3");
  assert.equal($("#next-slide").disabled, true);
  key("Home"); key("ArrowLeft");
  assert.equal($("#slide-index").textContent, "1 / 3");
  key(" "); key(" ", {shiftKey:true});
  assert.equal($("#slide-index").textContent, "1 / 3");
  for (const tag of ["input", "textarea", "select", "[contenteditable]", "nav", "dialog"]) {
    assert.ok(!key("ArrowRight", {target:{closest:selector => selector.includes(tag)}}).prevented);
  }
  assert.ok(!key(" ", {target:{closest:selector => selector === "button,a"}}).prevented);
  for (const flag of ["ctrlKey", "altKey", "metaKey", "defaultPrevented", "isComposing"]) {
    assert.ok(!key("ArrowRight", {[flag]:true}).prevented);
  }
  assert.equal($("#slide-index").textContent, "1 / 3");
  dispose();
  const again = c.mountReport(model, new URLSearchParams(), "briefing");
  assert.equal(listeners.get("keydown").size, 1);
  key("ArrowRight");
  assert.equal($("#slide-index").textContent, "2 / 3");
  again();
  assert.equal(listeners.get("fullscreenchange").size, 0);
});

test("Present fullscreen enters on demand and browser Escape restores the deck controls", async () => {
  const {c, $, document, dispatch, host, key} = reportHarness();
  const dispose = c.mountReport(model, new URLSearchParams(), "briefing");
  $("#present-briefing").focus();
  assert.equal(document.requests, 0);
  key("ArrowRight");
  await $("#present-briefing").onclick();
  assert.equal(document.fullscreenElement, host);
  assert.ok(host.classList.contains("presenting"));
  assert.equal($("#exit-briefing").hidden, false);
  document.fullscreenElement = null;
  dispatch("fullscreenchange");
  assert.ok(!host.classList.contains("presenting"));
  assert.equal($("#present-briefing").hidden, false);
  assert.equal(document.activeElement, $("#present-briefing"));
  assert.equal($("#slide-index").textContent, "2 / 3");
  await $("#present-briefing").onclick();
  await $("#exit-briefing").onclick();
  assert.equal(document.fullscreenElement, null);
  document.fullscreenElement = {};
  const exits = document.exits;
  dispose();
  assert.equal(document.exits, exits);
});

test("embedded Briefing remains usable when fullscreen is unavailable or rejected", async () => {
  for (const fullscreen of ["unsupported", "denied"]) {
    const {c, $, host, key} = reportHarness({fullscreen});
    const dispose = c.mountReport(model, new URLSearchParams(), "briefing");
    await $("#present-briefing").onclick();
    assert.ok(host.classList.contains("presenting"));
    key("ArrowRight");
    assert.equal($("#slide-index").textContent, "2 / 3");
    assert.ok(key("Escape").prevented);
    assert.ok(!host.classList.contains("presenting"));
    dispose();
  }
});

test("cancelling a pending fullscreen request does not re-enter presentation", async () => {
  const {c, $, host, document, dispatch} = reportHarness();
  let finish;
  host.requestFullscreen = () => new Promise(resolve => { finish = () => {
    document.fullscreenElement = host;
    dispatch("fullscreenchange");
    resolve();
  }; });
  const dispose = c.mountReport(model, new URLSearchParams(), "briefing");
  const pending = $("#present-briefing").onclick();
  await $("#exit-briefing").onclick();
  finish();
  await pending;
  assert.equal(document.fullscreenElement, null);
  assert.ok(!host.classList.contains("presenting"));
  assert.equal($("#present-briefing").hidden, false);
  dispose();
});

test("Bulletin sections navigate locally without replacing the exported route or filters", () => {
  const {c, $, host, contents, window, listeners} = reportHarness();
  const query = new URLSearchParams("view=bulletin&min=4&row=0&snapshot=saved&poll=0");
  const before = query.toString();
  const dispose = c.mountReport(model, query, "bulletin");
  assert.doesNotMatch(host.innerHTML, /href="#/);
  contents[2].onclick();
  assert.equal($("#report-section-2").scrolled.block, "start");
  assert.equal(contents[2].attributes["aria-current"], "location");
  assert.equal(query.toString(), before);
  assert.equal(listeners.size, 0);
  for (let i = 0; i < 5; i++) assert.ok(host.innerHTML.includes(`id="report-section-${i}"`));
  $("#print-report").onclick();
  assert.equal(window.prints, 1);
  dispose();
  assert.ok(contents.every(button => button.onclick === null));
});

test("empty reports install no presentation or section listeners", () => {
  const {c, host, listeners} = reportHarness();
  c.mountReport(model, new URLSearchParams("min=9999"), "briefing");
  assert.match(host.innerHTML, /No matching records/);
  assert.equal(listeners.size, 0);
});
