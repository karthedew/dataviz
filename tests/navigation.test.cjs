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
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/app.js"), "utf8"), context);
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
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/navigation.js"), "utf8"), context);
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

test("the notebook picker keeps report modes and canonicalizes legacy Presentation links", () => {
  const context = vm.createContext({esc:String, icon:() => "", btn:() => ""});
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/navigation.js"), "utf8"), context);
  const studies = {weather:{title:"Weather"}, lightning:{title:"Lightning"}};
  for (const [view, expected] of [["briefing", "briefing"], ["presentation", "briefing"], ["bulletin", "bulletin"], ["story", "observations"]]) {
    const links = [];
    context.insightsHeader({studies, kind:"weather"}, {
      view, link(key, label, cls, search) { if (key) links.push(search); return ""; },
    });
    assert.deepEqual(links, ["?view=" + expected, "?view=" + expected]);
  }
});

test("Briefing accepts legacy served, exported and Studio defaults without dropping selection", () => {
  for (const exported of [false, true]) {
    for (const kind of ["weather", "lightning"]) {
      for (const entry of ["presentation", "briefing", "default-presentation", "default-briefing", "default-bulletin"]) {
        const nodes = {"#info":{}, "#fullscreen":{}};
        const classes = new Set();
        const root = {style:{setProperty() {}}, classList:{
          toggle(name, on) { on ? classes.add(name) : classes.delete(name); },
          remove(...names) { names.forEach(name => classes.delete(name)); },
        }};
        const defaultView = entry.startsWith("default-") ? entry.slice(8) : undefined;
        const query = new URLSearchParams("min=4&row=2&tab=events&storm=west&product=clusters%402&snapshot=saved&poll=60");
        if (!defaultView) query.set("view", entry);
        const location = new URL(exported ? `http://localhost/export.html#${kind}?${query}` : `http://localhost/${kind}/?${query}`);
        let mounted, cleaned = false;
        const context = vm.createContext({
          document:{querySelector:selector => selector === "#atlas" ? root : nodes[selector]},
          URLSearchParams, location, initial:{kind:"timeseries", source:{variable:"Test"}}, pages:null,
          textures:{}, icons:{}, chartView() {}, cancelAnimationFrame() {}, clearInterval() {},
          clamp:(value, min, max) => Math.max(min, Math.min(max, value)),
          insightsHeader:() => "", notebookViews:() => "", bindHeader:() => () => {}, bindClearView:() => () => {},
          history:{state:{}, replaceState(state, title, url) { location.href = new URL(url, location).href; }},
          mountReport(model, selection, view) { mounted = {model, selection, view}; return () => { cleaned = true; }; },
        });
        for (const file of ["science", "app"]) {
          vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets", file + ".js"), "utf8"), context);
        }
        context.pages = exported ? {} : null;
        const dispose = context.mountAtlas({kind, defaultView, studies:{[kind]:{title:kind}},
          source:{variable:"Test"}, rows:[{value:4}], snapshot:"saved"});
        const expected = entry === "default-bulletin" ? "bulletin" : "briefing";
        assert.equal(mounted.view, expected);
        assert.equal(mounted.selection.get("view"), expected);
        for (const [key, value] of query) {
          if (key !== "view") assert.equal(mounted.selection.get(key), value, key);
        }
        assert.ok(classes.has("brief"));
        if (entry === "presentation") {
          const canonical = new URLSearchParams(exported ? location.hash.split("?")[1] : location.search);
          assert.equal(canonical.get("view"), "briefing");
          assert.equal(canonical.get("storm"), "west");
          if (exported) assert.match(location.hash, new RegExp(`^#${kind}\\?`));
        }
        dispose();
        assert.ok(cleaned);
      }
    }
  }
});

test("an older history service and page shell still allow loading a published week", async () => {
  const end = "2026-12-17T22:00:00Z";
  const nodes = {
    "#week-status": { classList: { toggle() {} } },
    "#week-choices": { isConnected: true }, "#week-pick": { value: "saved" }, "#week-open": {},
  };
  let destination;
  const context = vm.createContext({
    $: key => nodes[key], URL, dateLabel: String, esc: String, number: String,
    location: { href: "http://localhost/weather/", assign: url => { destination = url; } },
    fetch: async () => ({ ok: true, json: async () => ({ weeks: { [end]: "saved" }, sources: [] }) }),
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/navigation.js"), "utf8"), context);
  context.bindWeeks({ publication: { end, published: end }, analysisUrl: "/analysis/" }, () => {});
  await nodes["#week-status"].onclick();
  assert.doesNotMatch(nodes["#week-choices"].textContent || "", /Could not load history/);
  nodes["#week-open"].onclick();
  assert.equal(destination.searchParams.get("snapshot"), "saved");
});

test("one combined time status stays visible outside the collapsed menu with no separate calendar button", () => {
  const context = vm.createContext({esc: String, icon: () => "", btn: () => "", URLSearchParams});
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/navigation.js"), "utf8"), context);
  for (const kind of ["overview", "weather", "soh"]) {
    const model = {kind, studies:{}, publication:{}, analysisUrl:"/analysis/", snapshot:"week",
      period:{start:Date.UTC(2026,10,18), end:Date.UTC(2026,11,18)}};
    const html = context.insightsHeader(model, {link: () => ""});
    const visible = html.split('id="toolbar-items"')[0];
    assert.match(visible, /<button\b[^>]*id="week-status"[^>]+aria-haspopup="dialog"/);
    assert.doesNotMatch(visible.match(/<button\b[^>]*id="week-status"[^>]*>/)[0], /\bhidden\b/);
    assert.equal(html.match(/id="week-status"/g).length, 1);
    assert.doesNotMatch(html, /id="calendar"/);
    if (kind === "overview") assert.match(html, /analysis\/\?snapshot=week.*from=2026-11-18.*to=2026-12-18/);
  }
});

test("Live shows its browser refresh interval while Historic and native notebooks retain accurate status", async () => {
  const end = "2026-12-18T12:00:00Z";
  const history = {latest:"latest", weeks:{[end]:"latest"}, sources:[], pinned:false};
  for (const {following, browser, search, rate} of [
    {following:true, browser:true, search:"?view=briefing&poll=30", rate:"30 seconds"},
    {following:true, browser:true, search:"?view=briefing", rate:"1 minute"},
    {following:true, browser:true, search:"?view=briefing&poll=invalid", rate:"1 minute"},
    {following:true, browser:false, search:"?view=briefing&poll=30"},
    {following:false, browser:false, search:"?view=briefing&poll=30"},
  ]) {
    let now = Date.parse(end) + 30 * 60_000;
    const classes = new Set();
    const button = {classList:{toggle(name, on) { on ? classes.add(name) : classes.delete(name); }},
      setAttribute(key, value) { this[key] = value; }};
    const nodes = {"#week-status":button, "#week-choices":{isConnected:true}, "#time-picker":{},
      "#week-open":{}, "#week-pick":{value:"latest"}};
    const model = {kind:"weather", analysisUrl:"/analysis/", snapshot:"saved",
      publication:{end, published:end, live:true, following},
      ...(browser ? {snapshotUrl:"/api/snapshot"} : {}),
      ...(!following ? {period:{start:Date.parse(end) - 86400000, end:Date.parse(end)}} : {})};
    let picker, dialog;
    const context = vm.createContext({
      $:key => nodes[key], URL, URLSearchParams, dateLabel:String, esc:String, number:String,
      Date:class extends Date { static now() { return now; } },
      location:{href:"http://localhost/weather/" + search, search},
      fetch:async (url, options) => {
        assert.equal(url, "/api/history");
        assert.equal(options.cache, "no-store");
        return {ok:true, json:async () => history};
      },
    });
    for (const file of ["time-picker", "navigation"]) {
      vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets", file + ".js"), "utf8"), context);
    }
    context.timePicker = (host, selectedModel, available, open) => { picker = {host, selectedModel, available, open}; };
    const checkRate = () => {
      if (rate) {
        assert.ok(button.innerHTML.includes("Refresh every " + rate));
        assert.match(button.innerHTML, /class="refresh-rate"/);
        assert.match(button.innerHTML, /class="time-detail"/);
      } else assert.doesNotMatch(button.innerHTML, /Every |refresh-rate/);
    };
    context.bindWeeks(model, (title, html) => { dialog = {title, html}; });
    assert.match(button.innerHTML, /<svg\b[^>]*>[\s\S]*<rect\b/);
    assert.match(button.innerHTML, following ? /Live/ : /Historic/);
    if (following) assert.ok(button.innerHTML.includes(end + " UTC"));
    checkRate();
    assert.equal(classes.has("fresh"), following);
    await button.onclick();
    assert.match(dialog.title, /Time range/);
    assert.equal(picker.host, nodes["#time-picker"]);
    assert.equal(picker.selectedModel, model);
    assert.equal(picker.available, history);
    assert.equal(typeof picker.open, "function");
    assert.doesNotMatch(nodes["#week-choices"].innerHTML, /Reload the page|Restart the dashboard/);
    now += 3 * 3600000;
    button.refresh();
    assert.match(button.innerHTML, /<svg\b[^>]*>[\s\S]*<rect\b/);
    assert.match(button.innerHTML, following ? /Delayed.*UTC/ : /Historic/);
    assert.doesNotMatch(button.innerHTML, /Live/);
    checkRate();
    assert.equal(classes.has("fresh"), false);
  }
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
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/navigation.js"), "utf8"), context);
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
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/navigation.js"), "utf8"), context);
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
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/navigation.js"), "utf8"), context);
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
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/navigation.js"), "utf8"), context);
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

function bodiesContext() {
  const context = vm.createContext({ URL, URLSearchParams,
    esc: value => String(value).replaceAll("&", "&amp;").replaceAll('"', "&quot;").replaceAll("<", "&lt;"),
    icon: () => "", number: value => value.toLocaleString("en-US"), dateLabel: () => "Dec 17 · 15:00",
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/navigation.js"), "utf8"), context);
  return context;
}

test("instruments show optional reference metadata without inline operational readings", () => {
  const context = bodiesContext();
  const reading = { metric: "Focal plane temperature", register: "", value: 60.4, unit: "K", time: "2026-12-17T15:00:00Z" };
  const html = context.instrumentList([
    { name: "Imager", slug: "imager" },
    { code: "ABI", name: "Advanced Imager", slug: "abi", description: "Clouds & <smoke>",
      url: "https://example.org/instrument?x=1&y=2", calibration: [reading] },
  ]);
  assert.match(html, /data-instrument="imager"><div class="sensor-heading">[^]*Imager/);
  assert.match(html, /data-instrument="abi"><summary>[^]*Advanced Imager/);
  assert.match(html, /Clouds &amp; &lt;smoke>/);
  assert.match(html, /href="https:\/\/example.org\/instrument\?x=1&amp;y=2"[^]*Instrument information/);
  assert.doesNotMatch(html, /State of health|Focal plane|Calibration|readback|undefined/);
  assert.doesNotMatch(context.instrumentList([{ name: "Test", slug: "test", url: "javascript:alert(1)" }]), /href|details/);
  assert.equal(context.informationUrl("https://user:password@example.org/"), "");
  assert.equal(context.informationUrl("https://example.org\\evil"), "");
});

test("Bodies places instruments between ground track and position, with SOH separate from phenomenologies", () => {
  const context = bodiesContext();
  const body = { kind: "satellite", id: "123", agency: "Agency", group: "Fleet", description: "Mission description",
    url: "https://example.org/mission", elements: { MEAN_MOTION: 15, INCLINATION: 98.2 },
    instruments: [{ name: "Imager", slug: "imager" }], phenomena: ["weather", "missing"] };
  const options = { track: "<div>Ground track</div>", healthUrl: "/soh/123/",
    studies: { weather: { title: "Weather" } }, link: (page, label) => `<a href="/${page}/">${label}</a>` };
  const html = context.bodyDetails(body, options);
  const order = ["Mission description", "Mission information", "Ground track", "Instruments", "Altitude", "Current position", "Orbit period", "Inclination", "State of Health", "Related Phenomenologies"];
  for (let i = 1; i < order.length; i++) assert.ok(html.indexOf(order[i - 1]) < html.indexOf(order[i]), order[i]);
  assert.match(html, /96\.0 min/);
  assert.match(html, /98\.2°/);
  assert.match(html, /href="\/soh\/123\/"/);
  assert.doesNotMatch(html, /Related notebooks|href="\/missing/);
  assert.match(context.bodyDetails({ ...body, description: "" }, options), /Mission information/);

  const ground = context.bodyDetails({ ...body, kind: "ground", elements: undefined }, { ...options, track: "", position: "40°N 105°W" });
  assert.match(ground, /Instruments[^]*Elevation[^]*Not available[^]*Fixed position[^]*40°N 105°W/);
  assert.doesNotMatch(ground, /Ground track|Orbit period|Inclination|SGP4|position-time/);
});

test("body health links preserve the selected data and support exported dashboards", () => {
  const { bodyHealthUrl } = bodiesContext();
  assert.equal(bodyHealthUrl("IU.ANMO", { query: new URLSearchParams("snapshot=older&poll=30"), snapshot: "saved" }), "/soh/IU.ANMO/?poll=30&snapshot=saved");
  const range = new URL(bodyHealthUrl("123", { query: new URLSearchParams("snapshot=old&poll=0"),
    period: { start: Date.parse("2026-12-01T00:00:00Z"), end: Date.parse("2026-12-02T00:00:00Z") } }), "https://example.org");
  assert.equal(range.searchParams.get("from"), "2026-12-01T00:00:00.000Z");
  assert.equal(range.searchParams.get("to"), "2026-12-02T00:00:00.000Z");
  assert.equal(range.searchParams.has("snapshot"), false);
  assert.equal(bodyHealthUrl("Body & sensor", { embedded: true }), "#soh?body=Body+%26+sensor");
});

test("exported notebooks route to body SOH and back using the same embedded selection", () => {
  const { exportedNotebook } = bodiesContext();
  const overview = { kind: "overview", snapshot: "saved", period: { start: 1, end: 2 },
    soh: { bodies: [{ id: "IU.ADK", name: "Adak" }], rows: [{ body: "IU.ADK" }] } };
  const pages = { overview, weather: { kind: "weather" }, soh: { kind: "soh", bodyId: "IU.ADK" } };
  const health = exportedNotebook(pages, "overview", "#soh?body=IU.ADK");
  assert.equal(health.kind, "soh");
  assert.equal(health.bodyId, "IU.ADK");
  assert.equal(health.title, "Adak · State of Health");
  assert.equal(health.soh, overview.soh);
  assert.equal(health.period, overview.period);
  assert.equal(health.snapshot, "saved");
  assert.equal(exportedNotebook(pages, "overview", "#overview?body=IU.ADK"), overview);
  assert.equal(exportedNotebook(pages, "overview", "#weather"), pages.weather);
  assert.equal(exportedNotebook(pages, "soh", ""), pages.soh);
  assert.equal(exportedNotebook(pages, "soh", "#soh").bodyId, "IU.ADK");
  assert.equal(exportedNotebook(pages, "overview", "#missing"), overview);
});

test("a satellite without a track keeps its details and says what is missing", () => {
  const context = bodiesContext();
  const html = context.bodyDetails({ kind: "satellite", untracked: true, id: "37849", agency: "NOAA / NASA",
    instruments: [{ code: "VIIRS", name: "Imager" }] }, { healthUrl: "/soh/37849/?window=24h", healthPage: "soh/37849", link() {} });
  assert.match(html, /<h3>Ground track<\/h3><p>Track unavailable\. The published orbits don’t include this satellite\.<\/p>/);
  assert.match(html, /NOAA \/ NASA[^]*VIIRS[^]*Altitude[^]*Not available[^]*NORAD 37849/);
  assert.match(html, /href="\/soh\/37849\/\?window=24h" data-page="soh\/37849"/);
  assert.doesNotMatch(html, /SGP4|position-time|id="altitude"/);
  // A host without a health page for this body leaves the link out.
  assert.doesNotMatch(context.bodyDetails({ kind: "satellite", id: "1" }, { healthPage: "soh/1", link() {} }), /State of Health/);
});

test("the Bodies list offers a satellite without a track beside the others", () => {
  const context = bodiesContext();
  const panel = {};
  context.$ = () => ({});
  context.groupBrowser({ panel, groups: ["JPSS"], ground: [], tab: "satellites", hidden: new Set(), enabledGround: new Set(),
    sats: [{ id: "43013", name: "NOAA-20", group: "JPSS", positions: [[0, 0, 800]] }, { id: "37849", name: "Suomi NPP", group: "JPSS" }],
    groupColor: () => "#fff", expanded: "JPSS", search: "" });
  assert.match(panel.innerHTML, /Satellites <small>2<\/small>/);
  assert.match(panel.innerHTML, /data-sat="37849">Suomi NPP<small>No track<\/small>/);
  assert.equal(panel.innerHTML.match(/No track/g).length, 1);
});

test("a notebook address mounts at once and only Overview waits for the globe engines", async () => {
  async function boot({ active, load }) {
    const steps = [];
    const atlas = { style: { setProperty() {} } };
    const application = { active: () => active, mount: handle => { steps.push("mount"); application.handle = handle; } };
    if (load) application.load = () => { steps.push("load"); return load(); };
    const context = vm.createContext({
      document: { querySelector: () => atlas }, URLSearchParams, location: { search: "" }, pages: null, textures: {},
      initial: { kind: "timeseries", source: { variable: "Test" }, application }, chartView: () => steps.push("draw"),
    });
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/app.js"), "utf8"), context);
    const first = [...steps];
    await new Promise(setImmediate);
    return { first, steps, handle: application.handle };
  }
  const notebook = await boot({ active: { title: "Fire" }, load: async () => {} });
  assert.deepEqual(notebook.steps, ["draw", "mount"]);
  assert.deepEqual(["suspend", "resume", "capture", "restore", "place"].map(k => typeof notebook.handle[k]), Array(5).fill("function"));
  const overview = await boot({ load: async () => {} });
  assert.deepEqual(overview.first, ["load"]);
  assert.deepEqual(overview.steps, ["load", "draw", "mount"]);
  // A host without the deferred loader starts as before.
  assert.deepEqual((await boot({})).first, ["draw", "mount"]);
});
