const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const docs = path.join(__dirname, "..", "docs");
const html = fs.readFileSync(path.join(docs, "architecture.html"), "utf8");
const source = html.match(/<script id="uml-model">([\s\S]*?)<\/script>/)[1];
const { diagrams, umlIds, allUml } = vm.runInNewContext(
  source + "\n({ diagrams, umlIds, allUml })",
);

test("the architecture guide and the editable PlantUML agree", () => {
  assert.deepEqual([...umlIds].sort(), Object.keys(diagrams).sort());
  assert.equal(
    allUml(),
    fs.readFileSync(path.join(docs, "architecture.puml"), "utf8"),
    "Save All UML sources from the guide to docs/architecture.puml",
  );
});

test("every UML arrow connects two declared endpoints", () => {
  for (const diagram of Object.values(diagrams)) {
    const nodes = diagram.nodes ?? diagram.actors;
    for (const [from, to] of diagram.links ?? diagram.messages) {
      assert.ok(nodes[from], diagram.name + " missing " + from);
      assert.ok(nodes[to], diagram.name + " missing " + to);
    }
  }
});
