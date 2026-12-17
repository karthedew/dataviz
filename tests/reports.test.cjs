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
    const script = fs.readFileSync(path.join(__dirname, "../src/dataviz/assets", file + ".js"), "utf8");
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

test("presentation navigation and bulletin use the same subset and escape user data", () => {
  const controls = {};
  const $ = id => controls[id] ??= {};
  const handlers = {};
  const c = components({$,document:{
    addEventListener(key,fn){handlers[key] = fn;},
    removeEventListener(key){delete handlers[key];},
  }});
  const query = new URLSearchParams("min=8");
  const dispose = c.mountReport(model,query,"presentation");
  assert.match($("#slide").innerHTML,/12 °C/);
  $("#next-slide").onclick();
  assert.equal($("#slide-index").textContent,"2 / 3");
  $("#next-slide").onclick();
  assert.equal($("#next-slide").disabled,true);
  dispose();
  assert.equal(handlers.keydown,undefined);
  c.mountReport({...model,title:"<script>"},query,"bulletin");
  assert.match($("#briefing").innerHTML,/12 °C/);
  assert.match($("#briefing").innerHTML,/&lt;script>/);
  assert.ok(!$("#briefing").innerHTML.includes("<script>"));
});
