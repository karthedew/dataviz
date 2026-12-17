const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const ui = vm.createContext({ URLSearchParams, esc: String, icon: () => "" });
for (const file of ["products.js", "storms.js"]) {
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/dataviz/assets", file), "utf8"), ui);
}

test("series preserve zeroes and break the line at empty intervals", () => {
  const plot = ui.productPlot([0, 2, null, 3, null].map((value) => ({ value })));
  assert.equal(plot.low, 0);
  assert.equal(plot.high, 3);
  assert.equal(plot.populated, 3);
  assert.equal(plot.points[2].y, null);
  assert.equal(plot.path.match(/M/g).length, 2);
  assert.equal(ui.productPlot([{ value: null }]), null);
  const single = ui.productPlot([{ value: 0 }]);
  assert.equal(single.points[0].x, 50);
  assert.equal(single.points[0].y, 50);
});

test("analysis links pin the product version and snapshot only on the served site", () => {
  const product = { key: "energy@2.1.0" };
  assert.equal(ui.productAnalysisLink({}, product), "");
  const html = ui.productAnalysisLink({ analysisUrl: "/analysis/", snapshot: "ABC" }, product);
  const url = new URL(html.match(/href="([^"]+)"/)[1], "http://localhost");
  assert.deepEqual(Object.fromEntries(url.searchParams), {
    study: "products", product: product.key, snapshot: "ABC",
  });
});

test("cluster IDs resolve within the selected version and empty catalogs stay hidden", () => {
  const original = { initial: "region", choices: [{ id: "region" }] };
  function recipe(version) {
    return {
      name: "Flash groups", kind: "storms", key: "flashes@" + version, version,
      storms: { initial: "first", choices: [{ id: "first" }, { id: "same", version }] },
    };
  }
  const sources = ui.stormSources(original, [
    { kind: "series" }, recipe("1.0.0"), recipe("2.0.0"), { kind: "storms", storms: null },
  ]);
  assert.equal(sources.length, 3);
  assert.equal(ui.stormSelection(sources, "", "region").choice.id, "region");
  assert.equal(ui.stormSelection(sources, "flashes@2.0.0", "same").choice.version, "2.0.0");
  assert.equal(ui.stormSelection(sources, "flashes@1.0.0", "missing").choice.id, "first");
  assert.equal(ui.stormSelection(sources, "removed", "same").source.spec, original);
});
