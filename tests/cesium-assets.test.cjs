const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

test("the standalone globe has its workers and can interpolate across IAU chunks offline", async () => {
  const frame = vm.createContext({
    atob, btoa, Blob, URL, TextEncoder, TextDecoder,
    TransformStream, ReadableStream, WritableStream,
    setTimeout, clearTimeout, performance,
  });
  frame.global = frame.self = frame;
  for (const script of ["cesium.js", "cesium-assets.js"]) {
    const source = fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/vendor", script), "utf8");
    assert.ok(!source.toLowerCase().includes("</script"));
    if (script === "cesium.js") {
      // Chromium refuses a second worker blob import in a file:// export.
      assert.ok(source.includes('${CESIUM_WORKERS}'));
      assert.ok(!source.includes('importScripts('));
    }
    vm.runInContext(source, frame, { filename: script });
  }
  const workers = vm.runInNewContext(frame.CESIUM_WORKERS + "; CesiumWorkers");
  assert.equal(typeof workers.transferTypedArrayTest, "function");
  assert.equal(typeof workers.createVerticesFromHeightmap, "function");

  const xys = frame.Cesium.CelestialFrameTransforms.iau2006XysData;
  const boundary = 2442396.5 + 19000;
  await xys.preload(boundary - 10, 0, boundary + 10, 0);
  const sample = xys.computeXysRadians(boundary - 0.5, 0);
  assert.ok(Math.abs(sample.x - 0.0026392360704873123) < 1e-15);
  assert.ok(Math.abs(sample.y - 0.000024611650834357614) < 1e-15);
  assert.ok(Math.abs(sample.s + 2.6238038034213387e-8) < 1e-15);
});
