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
