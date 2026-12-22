const fs = require("node:fs");
const path = require("node:path");

// Use the production manifest, libraries and entry point. Tests adapt DOM/GPU
// boundaries, not the module graph or the classes registered in the notebook.
module.exports = function workspaceScript() {
  const root = path.join(__dirname, "../../src/constellation_insights");
  const read = name => fs.readFileSync(path.join(root, name), "utf8");
  const bundle = JSON.parse(read("ui/browser/bundle.json"));
  const libraries = bundle.libraries.map(name => read(`assets/${name}`)).join("\n");
  const reports = read("ui/browser/solar-reports.js")
    .replace("/* solar-renderers */", read("assets/solar-plots.js"));
  const reportStyle = read("assets/solar-plots.css") + read("ui/browser/solar-reports.css");
  const style = bundle.styles.map(name => read(`ui/browser/${name}`)).join("\n");
  const modules = bundle.modules.map(name => read(`ui/browser/${name}`)).join("\n");
  return `(() => {
    const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
    ${libraries}
    ${reports}
    const solarReportStyle = ${JSON.stringify(reportStyle)};
    const workspaceStyle = ${JSON.stringify(style)};
    ${modules}
  })();`;
};
