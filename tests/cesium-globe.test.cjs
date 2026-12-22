const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const frame = vm.createContext({
  atob, btoa, Blob, URL, TextEncoder, TextDecoder, AbortController,
  TransformStream, ReadableStream, WritableStream, setTimeout, clearTimeout, performance,
});
frame.global = frame.self = frame;
for (const file of ["vendor/cesium.js", "vendor/three.js", "globe.js", "tiles.js", "terrain.js", "cesium-globe.js", "space.js"]) {
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets", file), "utf8"), frame, {filename: file});
}

test("Cesium enables day/night and relief shading without vertex normals", () => {
  frame.textures = {night: "black-marble.webp", clouds: "clouds.webp"};
  const { fabric } = frame.createEarthLighting({
    Material: class { constructor(options) { Object.assign(this, options); } },
    Cartesian3: frame.Cesium.Cartesian3,
  });
  // Globe.makeShadersDirty tests the entire source, comments included.
  assert.doesNotMatch(fabric.source, /slope|normalEC/);
  assert.match(fabric.source, /cross\(dFdx\(eye\), dFdy\(eye\)\)/);
});

test("a global view stays local and details use the shared levels and attribution", async () => {
  const requests = [];
  const C = {
    Credit: class { constructor(html, visible) { Object.assign(this, { html, visible }); } },
    WebMercatorTilingScheme: class {},
    SingleTileImageryProvider: class { constructor(options) { Object.assign(this, options); } },
    UrlTemplateImageryProvider: class {
      errorEvent = { addEventListener() {} };
      constructor(options) { Object.assign(this, options); }
      requestImage(...args) { requests.push(args); }
    },
    ImageryLayer: class {
      constructor(source, options) { this.source = source; Object.assign(this, options); }
    },
  };
  const layers = [];
  const globe = { imageryLayers: {
    addImageryProvider(p) { layers.push(p); }, add(l) { layers.push(l); },
  } };
  frame.document = { createElement: () => ({}) };
  frame.textures = {day: "local.webp"};
  frame.navigator = {onLine: true};
  const detail = frame.createEarthImagery(globe, C);
  const {source} = detail;
  assert.equal(layers[0].url, "local.webp");
  assert.equal(layers[1], detail);
  assert.equal(source.maximumLevel, 14);
  assert.ok(source.tilingScheme instanceof C.WebMercatorTilingScheme);
  for (let z = 0; z < 5; z++) {
    assert.equal((await source.requestImage(0, 0, z)).width, 1);
    assert.equal(source.getTileCredits(0, 0, z), undefined);
  }
  const request = {};
  source.requestImage(53, 97, 8, request);
  assert.deepEqual(requests, [[53, 97, 8, request]]);
  assert.match(source.url, /s2cloudless_3857/);
  const [credit, terrain] = source.getTileCredits(53, 97, 8);
  assert.match(terrain.html, /Mapzen terrain/);
  assert.equal(credit.visible, true);
  assert.match(credit.html, /Copernicus Sentinel data/);
  frame.navigator.onLine = false;
  assert.equal(frame.createEarthImagery(globe, C).show, false);
});

test("WGS84 overlay remains centered at runway scale, at the date line, and with an offset panel", () => {
  const camera = new frame.THREE.PerspectiveCamera(38, 1, 0.00001, 120);
  const world = { camera, scene: new frame.THREE.Scene(), w: 1280, h: 560, ready: true,
    update() { view.paint(0); }, paint() {}, elevation() { return 0; },
  };
  frame.createCesiumWorld = () => world;
  const view = frame.createSpaceView({}, {
    center: [22, -92], sats: [], layout: () => ({ x: 761, y: 274, r: 215 }),
  });
  const {Cartographic, Cartesian3} = frame.Cesium;
  for (const [lat, lon, height] of [[39.85,-104.67,14], [-41,179.999,7], [77,14,35786]]) {
    view.setView(lat,lon,height);
    const point = view.project(lon,lat);
    assert.ok(point.visible);
    assert.ok(Math.abs(point.x - 761) < 1e-6 && Math.abs(point.y - 274) < 1e-6);
    assert.equal(view.project(lon + 180, -lat).visible, false);
    const pos = camera.position.clone().multiplyScalar(6378137);
    const eye = Cartographic.fromCartesian(new Cartesian3(pos.x,pos.y,pos.z));
    assert.ok(Math.abs(eye.height - height * 1000) < 0.001);
    view.zoomBy(1, [761,274]);
    assert.ok(view.project(lon,lat).visible);
    assert.ok(camera.position.length() < pos.length() / 6378137);
  }
});

test("Terrarium RGB carries, fractional metres and ocean depths decode before sampling", () => {
  assert.deepEqual([...frame.terrariumHeights([
    127, 255, 255, 255, 128, 0, 0, 255, 128, 255, 128, 255, 129, 0, 0, 255, 137, 219, 68, 255,
  ])], [0, 0, 255.5, 256, 2523.265625]);
});

test("the geographic heightmap is continuous at DEM tile boundaries and the date line", async () => {
  const calls = [];
  const terrain = frame.createEarthTerrain(frame.Cesium, async (key, signal) => {
    const [z, x, y] = key.split("/").map(Number);
    assert.equal(z, 4);
    calls.push({ key, signal });
    return new Float32Array(256 ** 2).fill(x + y * 16);
  });
  const provider = terrain.provider;
  const height = (tile, x, y, lonFraction, latFraction) => {
    const rectangle = provider.tilingScheme.tileXYToRectangle(x, y, 6);
    return tile.interpolateHeight(rectangle, rectangle.west + rectangle.width * lonFraction,
      rectangle.south + rectangle.height * latFraction);
  };
  await provider.requestTileGeometry(0, 0, 2);
  await provider.requestTileGeometry(0, 0, 6);
  assert.equal(calls.length, 0, "no downloads in space or outside Mercator coverage");
  const nw = await provider.requestTileGeometry(63, 31, 6);
  const ne = await provider.requestTileGeometry(64, 31, 6);
  const se = await provider.requestTileGeometry(64, 32, 6);
  assert.equal(calls.length, 4, "neighboring meshes share their source tiles");
  assert.equal(height(nw, 63, 31, 1, 0.5), height(ne, 64, 31, 0, 0.5));
  assert.equal(height(ne, 64, 31, 0.5, 0), height(se, 64, 32, 0.5, 1));
  assert.equal(height(ne, 64, 31, 0, 0), 127.5);
  const west = await provider.requestTileGeometry(0, 31, 6);
  const east = await provider.requestTileGeometry(127, 31, 6);
  assert.equal(height(west, 0, 31, 0, 0.5), height(east, 127, 31, 1, 0.5));
  terrain.destroy();
  assert.ok(calls.every(({ signal }) => signal.aborted));
});

test("failed elevation requests let Cesium upsample instead of creating a hole", async () => {
  const terrain = frame.createEarthTerrain(frame.Cesium, async () => { throw new Error("offline"); });
  await assert.rejects(terrain.provider.requestTileGeometry(42, 30, 6), /coarser terrain/);
  terrain.destroy();
});

test("tilt, rotation and zoom keep the elevated target centered without moving satellite altitudes", () => {
  const camera = new frame.THREE.PerspectiveCamera(38, 1, 0.00001, 120);
  let ground = 4350, last, occluded = false;
  const world = { camera, scene: new frame.THREE.Scene(), w: 1280, h: 560, ready: true,
    nearGround: true,
    update() { view.paint(0); }, paint() {},
    elevation() { return ground; },
    pick(ray) { return occluded ? frame.Cesium.Ray.getPoint(ray, 1200) : undefined; },
  };
  frame.createCesiumWorld = () => world;
  const el = { setPointerCapture() {} };
  const view = frame.createSpaceView(el, {
    center: [0, 0], sats: [], layout: () => ({ x: 761, y: 274, r: 215 }),
    onTerrainView(state) { last = state; },
  });
  const lon = -121.76, lat = 46.853;
  const centered = () => {
    const p = view.project(lon, lat);
    assert.ok(p.visible);
    assert.ok(Math.abs(p.x - 761) < 1e-6 && Math.abs(p.y - 274) < 1e-6);
  };
  view.setView(lat, lon, 12, 70, 0);
  centered();
  const { Cartesian3 } = frame.Cesium;
  const meters = () => camera.position.clone().multiplyScalar(6378137);
  const target = Cartesian3.fromDegrees(lon, lat, ground);
  assert.ok(Math.abs(Cartesian3.distance(meters(), target) - 12000) < 1e-5);
  const satellite = view.project(lon, lat, 1.1);
  ground = 350;
  assert.deepEqual(view.project(lon, lat, 1.1), satellite);
  ground = 4350;
  el.onpointerdown({ target: { closest() {} }, clientX: 0, clientY: 0, shiftKey: true,
    pointerId:1, button:0, preventDefault() {},
  });
  el.onpointermove({clientX: -100, clientY: -100, pointerId:1});
  el.onlostpointercapture({pointerId:1});
  assert.equal(last.tilt, 75);
  assert.equal(last.heading, 325);
  centered();
  view.zoomBy(1);
  centered();
  assert.ok(Cartesian3.distance(meters(), target) < 12000);
  occluded = true;
  assert.equal(view.project(lon, lat).visible, false);
  occluded = false;
  world.elevation = (x, y) => x === lon && y === lat ? 100 : 5200;
  view.orient(75, 90);
  assert.ok(frame.Cesium.Cartographic.fromCartesian(meters()).height > 5449);
  centered();
});

test("dragging from a satellite label moves Earth and the next drag works after release or cancellation", () => {
  const camera = new frame.THREE.PerspectiveCamera(38, 1, 0.00001, 120);
  let view, captured;
  const world = {camera, scene:new frame.THREE.Scene(), w:1280, h:560, ready:true,
    update() { view.paint(0); }, paint() {}, elevation() { return 0; },
  };
  frame.createCesiumWorld = () => world;
  const el = {setPointerCapture(id) { captured = {target:this, id}; }};
  const marker = {
    matches: selector => selector === ".craft",
    classList:{contains: name => name === "craft"},
    closest: selector => /button|\.craft/.test(selector) && !selector.includes(":not(.craft)") ? marker : null,
    setPointerCapture(id) { captured = {target:this, id}; },
  };
  const label = {closest: marker.closest};
  view = frame.createSpaceView(el, {
    center:[22, -92], sats:[], layout:() => ({x:640, y:274, r:215}),
  });
  view.paint(0);
  for (const end of ["pointerup", "pointercancel"]) {
    let prevented = false;
    const event = {target:label, clientX:100, clientY:100, pointerId:1, button:0, buttons:1,
      preventDefault() { prevented = true; },
    };
    const before = camera.position.clone();
    el.onpointerdown(event);
    el.onpointermove({...event, clientX:109, clientY:106});
    assert.ok(camera.position.distanceTo(before) > 1e-6, "marker-origin drag rotates Earth");
    assert.equal(prevented, true, "handled drag suppresses browser focus and selection defaults");
    assert.equal(captured.target, marker, "capture retains the marker as the target for a stationary tap");
    const ownPointer = camera.position.clone();
    el.onpointermove({...event, pointerId:2, clientX:160, clientY:160});
    assert.deepEqual(camera.position, ownPointer, "another pointer cannot move the active drag");
    el["on" + end]?.({...event, pointerId:2, buttons:0});
    el.onpointermove({...event, clientX:115, clientY:110});
    assert.ok(camera.position.distanceTo(ownPointer) > 1e-6, "another pointer cannot release the active drag");
    el["on" + end]?.({...event, buttons:0});
    const released = camera.position.clone();
    el.onpointermove({...event, clientX:160, clientY:160, buttons:0});
    assert.deepEqual(camera.position, released, "movement after release does not keep dragging");
    // Browsers implicitly release capture on pointerup and pointercancel.
    el.onlostpointercapture({...event, buttons:0});
  }
  for (const tag of ["button", "a"]) {
    const control = {classList:{contains:() => false}};
    const target = {closest: selector => selector.split(/,\s*/).includes(tag) ? control : null};
    let prevented = false;
    const event = {target, clientX:100, clientY:100, pointerId:1, button:0, buttons:1,
      preventDefault() { prevented = true; },
    };
    captured = null;
    const before = camera.position.clone();
    el.onpointerdown(event);
    el.onpointermove({...event, clientX:130, clientY:130});
    assert.deepEqual(camera.position, before, `ordinary ${tag} controls do not start camera drag`);
    assert.equal(prevented, false, `ordinary ${tag} controls retain their default behavior`);
    assert.equal(captured, null);
  }
});
