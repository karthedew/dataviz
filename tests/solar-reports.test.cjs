const assert = require("node:assert/strict");
const workspaceScript = require("./helpers/workspace-runtime.cjs");
const test = require("node:test");
const vm = require("node:vm");

// Run the registered custom elements and the same renderer assembly as runtime().
// Only shadow-root lookup and the nodes touched by the handlers are adapted.
function setup() {
  const registered = new Map();
  const context = vm.createContext({
    URL, setTimeout, clearTimeout, Date, HTMLElement: class {},
    CSSStyleSheet: class { replaceSync() {} },
    customElements: { get: name => registered.get(name), define: (name, value) => registered.set(name, value) },
    document: { baseURI: "https://example.test/" }, addEventListener() {},
    $() { throw new Error("A solar report queried the page instead of its own shadow root"); },
  });
  vm.runInContext(workspaceScript(), context);

  function node() {
    return {
      hidden: false, style: {}, attributes: new Map(), textContent: "",
      setAttribute(name, value) { this.attributes.set(name, String(value)); },
    };
  }
  return (name, view) => {
    const component = new (registered.get(name))();
    let nodes;
    component.content = html => {
      component.rendered = html;
      nodes = new Map();
      if (html.includes('id="sd-sources"')) nodes.set("#sd-sources", node());
      if (html.includes('class="kp-sources"')) {
        const sources = node(); sources.hidden = true;
        nodes.set(".kp-sources", sources);
      }
      if (html.includes('id="sw-traces"')) {
        const plot = node(), cursor = node();
        plot.querySelector = selector => selector === "i" ? cursor : null;
        plot.getBoundingClientRect = () => ({ left: 0, width: 300 });
        nodes.set("#sw-traces", plot);
        nodes.set("#sw-readout", node());
      }
      component.shadowRoot = { querySelector: selector => nodes.get(selector) ?? null };
    };
    component.view = view;
    component.draw();
    return { component, node: selector => nodes.get(selector) };
  };
}

const start = Date.parse("2026-12-16T00:00Z");
const days = Array.from({ length: 7 }, (_, i) => ({
  date: new Date(start + i * 86400000).toISOString().slice(0, 10),
  kp: i, product: i < 3 ? "3-day" : "27-day", issued: "2026-12-15T22:00Z",
}));
const kp = { days, end: "2026-12-16T12:00Z", observed: [{ time: "2026-12-16T09:00Z", kp: 2 }] };

test("the forecast component renders seven original cards without extending flare probabilities", () => {
  const mount = setup();
  const { component } = mount("ci-space-weather-forecast", {
    kp, forecast: { issued: "2026-12-15T22:00Z", days: [{ date: days[0].date, c: 80, m: 10, x: 0, proton: 1 }] },
  });
  const cards = [...component.rendered.matchAll(/<li class="panel kp-day[\s\S]*?<\/li>/g)].map(match => match[0]);
  assert.equal(cards.length, 7);
  assert.match(component.rendered, /7-day forecast/);
  assert.match(cards[0], /Max Kp <strong>0<\/strong>/);
  assert.match(cards[0], /C 80% · M 10% · X 0% · Proton 1%/);
  assert.match(cards[6], /27-day outlook/);
  assert.doesNotMatch(cards[6], /C 80%|M 10%|Proton 1%/);
  for (const day of days) assert.ok(component.rendered.includes(`datetime="${day.date}"`));
});

test("Planetary Kp Sources toggles only the control's own component", () => {
  const mount = setup(), first = mount("ci-planetary-kp", { kp }), second = mount("ci-planetary-kp", { kp });
  assert.match(first.component.rendered, /Planetary Kp/);
  assert.match(first.component.rendered, /Measured Kp 2/);
  assert.equal(first.node(".kp-sources").hidden, true);
  first.node("#sd-sources").onclick();
  assert.equal(first.node(".kp-sources").hidden, false);
  assert.equal(first.node("#sd-sources").attributes.get("aria-expanded"), "true");
  assert.equal(second.node(".kp-sources").hidden, true);
  assert.equal(second.node("#sd-sources").attributes.get("aria-expanded"), "false");
  second.node("#sd-sources").onclick();
  first.node("#sd-sources").onclick();
  assert.equal(first.node(".kp-sources").hidden, true);
  assert.equal(second.node(".kp-sources").hidden, false);
});

test("two activity reports keep wind keyboard inspection and readouts independent", () => {
  const mount = setup();
  const events = { start: "2026-12-16T00:00Z", end: "2026-12-17T00:00Z", events: [
    { id: "flare-a", peak: "2026-12-16T00:10Z", class: "C1.0" },
  ] };
  const first = mount("ci-solar-activity", { events, wind: { start, step: 600000, speed: [400, 420, null], bz: [1, 0, -2] } });
  const second = mount("ci-solar-activity", { events, wind: { start, step: 600000, speed: [500, 530, 550], bz: [3, null, -4] } });
  for (const title of ["Flares by class", "Daily flare activity", "Speed and Bz", "Cumulative flares above each peak flux"])
    assert.ok(first.component.rendered.includes(title));
  const secondInitial = second.node("#sw-readout").textContent;
  let prevented = 0;
  const key = (report, value) => report.node("#sw-traces").onkeydown({ key: value, preventDefault() { prevented++; } });
  key(first, "Home");
  assert.match(first.node("#sw-readout").textContent, /Speed 400 km\/s · Bz 1 nT/);
  assert.equal(first.node("#sw-traces").attributes.get("aria-valuenow"), "0");
  assert.equal(second.node("#sw-readout").textContent, secondInitial);
  key(first, "ArrowRight");
  assert.match(first.node("#sw-readout").textContent, /Speed 420 km\/s · Bz 0 nT/);
  const firstRetained = first.node("#sw-readout").textContent;
  key(second, "Home");
  assert.match(second.node("#sw-readout").textContent, /Speed 500 km\/s · Bz 3 nT/);
  assert.equal(first.node("#sw-readout").textContent, firstRetained);
  key(second, "End");
  assert.match(second.node("#sw-readout").textContent, /Speed 550 km\/s · Bz -4 nT/);
  assert.equal(first.node("#sw-readout").textContent, firstRetained);
  assert.equal(prevented, 4);
});
