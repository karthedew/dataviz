const assert = require("node:assert/strict");
const test = require("node:test");
const vm = require("node:vm");
const workspaceScript = require("./helpers/workspace-runtime.cjs");

function details(view) {
  const registered = new Map();
  const context = vm.createContext({
    URL, Date, setTimeout, clearTimeout, HTMLElement: class {},
    CSSStyleSheet: class { replaceSync() {} },
    customElements: { get: name => registered.get(name), define: (name, value) => registered.set(name, value) },
    document: { baseURI: "https://example.test/" }, addEventListener() {},
  });
  vm.runInContext(workspaceScript(), context);
  const card = new (registered.get("ci-details"))();
  const box = { writes: 0, set innerHTML(value) { this.html = value; this.writes++; } };
  const trouble = {};
  card.content = () => { box.html = ""; };
  card.shadowRoot = { querySelector: selector => selector === ".trouble" ? trouble : box };
  card.view = view;
  card.draw();
  return { card, box };
}
const selected = { name: "flare", status: "selected", id: "a" };

test("detail cards render plain summaries and escaped source fields through the real component", () => {
  const { card, box } = details({
    fields: ["name", "when", "summary", "Position", "Code"],
    rows: { a: ["Region <1>", "15 Dec · UTC", "2 spots", "3° south", "<script>bad</script>"], b: ["Region 2", null, null, null, "B"] },
    presentation: { title: "name", subtitle: "when", summary: "summary", columns: ["Position"], secondary: ["Code"] },
  });
  card.show(selected);
  assert.match(box.html, /<h3 class="record-title">Region &#60;1&#62;<\/h3>/);
  assert.match(box.html, /record-subtitle">15 Dec · UTC/);
  assert.match(box.html, /record-summary">2 spots/);
  assert.match(box.html, /<details class="record-secondary"><summary>Report details<\/summary>/);
  assert.ok(box.html.indexOf("3° south") < box.html.indexOf("<details"));
  assert.match(box.html, /&#60;script&#62;bad&#60;\/script&#62;/);
  assert.ok(!box.html.includes("<script>"));
  const writes = box.writes;
  card.show(selected);
  assert.equal(box.writes, writes, "unrelated store updates preserve disclosure DOM and keyboard focus");
  card.draw();
  card.show(selected);
  assert.match(box.html, /Region &#60;1&#62;/, "a redraw restores the same selected record");
  card.show({ ...selected, id: "b" });
  assert.match(box.html, /Region 2/);
  assert.ok(!box.html.includes("record-subtitle"));
  assert.match(box.html, /<dd>—<\/dd>/);
  card.show({ ...selected, id: "gone", status: "unavailable" });
  assert.match(box.html, /isn&#39;t available/);
  assert.ok(!box.html.includes("record-card"));
});

test("unconfigured details retain the definition list and selection prompt", () => {
  const { card, box } = details({ fields: ["Class"], rows: { a: ["C1.0"] } });
  card.show({ name: "flare", id: null, status: "empty" });
  assert.match(box.html, /Select a flare/);
  card.show(selected);
  assert.equal(box.html, "<dl><dt>Class</dt><dd>C1.0</dd></dl>");
});

test("compact cards keep the header brief and explanations in a disclosure", () => {
  const { card, box } = details({
    fields: ["name", "when", "label", "Location", "Duration", "Explanation"],
    rows: { a: ["B2.7", "15 Dec · 12:00 UTC", "flare", "21° north", "2 h 26 min", "Coordinates use the region center."] },
    presentation: { title: "name", subtitle: "when", summary: "label", columns: ["Location", "Duration"], secondary: ["Explanation"], layout: "compact" },
  });
  card.show(selected);
  assert.match(box.html, /class="record-card record-compact"/);
  const header = box.html.split("</header>")[0];
  assert.match(header, /record-title">B2.7/);
  assert.match(header, /record-summary">flare/);
  assert.match(header, /record-subtitle">15 Dec · 12:00 UTC/);
  assert.ok(box.html.indexOf("Coordinates use") > box.html.indexOf("<details"));
  assert.ok(!header.includes("Coordinates use"));
  assert.ok(!box.html.includes("details open"));
});

// Exercise the shipped table, including its real mouse/keyboard selection handlers.
function setup({ page = null, length = 125, filtered = false } = {}) {
  const registered = new Map();
  const context = vm.createContext({
    URL, setTimeout, clearTimeout, Date, HTMLElement: class {},
    CSSStyleSheet: class { replaceSync() {} },
    customElements: { get: name => registered.get(name), define: (name, value) => registered.set(name, value) },
    document: { baseURI: "https://example.test/" }, addEventListener() {},
  });
  vm.runInContext(workspaceScript(), context);
  class Element {
    constructor() { this.listeners = new Map(); this.children = []; this.builds = 0; }
    addEventListener(type, listener) { this.listeners.set(type, listener); }
    dispatch(type, target, key) {
      this.listeners.get(type)({ type, target, key, preventDefault() {} });
    }
    set innerHTML(html) {
      this.builds++;
      this.children = [...html.matchAll(/<tr tabindex="0" data-id="([^"]+)">/g)].map((match, i) => ({
        dataset: { id: match[1] }, parentNode: this, offsetTop: 40 + i * 24, offsetHeight: 24,
        closest: function (selector) { return selector === "tr[data-id]" ? this : null; },
      }));
    }
  }
  const table = new (registered.get("ci-table"))();
  const nodes = new Map(["tbody", ".note", ".trouble", ".scroll", ".bar", ".count", ".previous", ".next"].map(name => [name, new Element()]));
  nodes.get("tbody").previousElementSibling = { offsetHeight: 40 };
  Object.assign(nodes.get(".scroll"), { scrollTop: 0, clientHeight: 120 });
  table.content = () => {};
  table.shadowRoot = {
    querySelector: selector => nodes.get(selector),
    querySelectorAll: () => nodes.get("tbody").children,
  };
  let state = { name: "flare", id: null, status: "empty" }, range = null;
  table.store = {
    state: () => state, range: () => range,
    select(_, id) { state = { ...state, id, status: id === null ? "empty" : "selected" }; table.show(state); },
  };
  table.view = {
    columns: ["Class"], ids: Array.from({ length }, (_, i) => String(i)),
    rows: Array.from({ length }, (_, i) => [`C${i}.0`]), page,
    ...(filtered ? { filter: { name: "span" }, times: Array.from({ length }, (_, i) => i) } : {}),
  };
  table.draw();
  table.show(state);
  return {
    table, node: name => nodes.get(name), ids: () => nodes.get("tbody").children.map(row => row.dataset.id),
    show: () => table.show(state),
    select: id => table.store.select(table, id),
    filter(value) { range = value; table.show(state); },
  };
}

test("a scrolling table shows every row and keeps its DOM and scroll position during selection updates", () => {
  const { table, node, ids, select, show } = setup();
  assert.equal(ids().length, 125);
  assert.equal(node(".bar").hidden, true);
  assert.equal(node(".previous").hidden, true);
  assert.equal(node(".next").hidden, true);
  const body = node("tbody"), target = body.children[124];
  node("tbody").dispatch("keydown", target, "Enter");
  assert.equal(target.ariaSelected, "true");
  assert.equal(body.children[124], target);
  assert.ok(node(".scroll").scrollTop > 0, "selection is revealed inside the table");
  node(".scroll").scrollTop = 170;
  show();
  assert.equal(node(".scroll").scrollTop, 170);
  node("tbody").dispatch("click", target);
  assert.equal(target.ariaSelected, "false");
  select("3");
  assert.equal(body.children[3].ariaSelected, "true");
  table.turn(1);
  assert.equal(table.page, 0);
  assert.equal(body.builds, 1, "replay selection updates never rebuild the list");
});

test("scrolling tables retain exclusive interval filtering and explain hidden selections and empty results", () => {
  const { node, ids, select, filter } = setup({ length: 8, filtered: true });
  select("7");
  filter([2, 5]);
  assert.deepEqual(ids(), ["2", "3", "4"]);
  assert.equal(node(".note").textContent, "The selected flare is outside the filtered range.");
  assert.equal(node(".count").textContent, "3 of 8 in the filtered range");
  assert.equal(node(".previous").hidden, true);
  assert.equal(node(".next").hidden, true);
  filter([10, 12]);
  assert.deepEqual(ids(), []);
  assert.equal(node(".count").textContent, "0 of 8 in the filtered range · No rows");
  filter(null);
  assert.equal(ids().length, 8);
  assert.equal(node(".note").hidden, true);
  assert.equal(node("tbody").children[7].ariaSelected, "true");
});

test("an empty scrolling table has a readable empty state and no paging controls", () => {
  const { table, node, ids } = setup({ length: 0 });
  assert.deepEqual(ids(), []);
  assert.equal(table.page, 0);
  assert.equal(node(".bar").hidden, false);
  assert.equal(node(".count").textContent, "No rows");
  assert.equal(node(".previous").hidden, true);
  assert.equal(node(".next").hidden, true);
});

test("positive page sizes keep paging and follow a selection on another page", () => {
  const { table, node, ids, select, show } = setup({ page: 2, length: 6 });
  assert.deepEqual(ids(), ["0", "1"]);
  assert.equal(node(".previous").hidden, false);
  assert.equal(node(".previous").disabled, true);
  node(".next").onclick();
  assert.deepEqual(ids(), ["2", "3"]);
  select("5");
  assert.deepEqual(ids(), ["4", "5"]);
  assert.equal(node(".next").disabled, true);
  table.turn(0);
  show();
  assert.deepEqual(ids(), ["0", "1"], "an unchanged selection preserves the reader's chosen page");
});
