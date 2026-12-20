const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const assets = path.join(__dirname, "../src/constellation_insights/assets");
const libraries = vm.createContext({
  atob, btoa, Blob, URL, TextEncoder, TextDecoder, AbortController,
  TransformStream, ReadableStream, WritableStream, setTimeout, clearTimeout, performance,
});
libraries.global = libraries.self = libraries;
for (const file of ["vendor/cesium.js", "vendor/three.js"])
  vm.runInContext(fs.readFileSync(path.join(assets, file), "utf8"), libraries);

// Keep real camera and Julian-date math, replacing only the browser/GPU boundary.
function sceneHarness({moonTexture = "/assets/textures/moon.jpg?v=local"} = {}) {
  const scenes = [], imageRequests = [], frames = new Map(), listeners = new Map();
  let frameId = 0;
  const element = () => ({
    style:{}, dataset:{}, children:[],
    getContext: type => type === "2d" ? {setTransform() {}} : {},
    prepend(child) { this.children.unshift(child); },
    classList:{add() {}},
  });
  const paths = element(), markers = element(), credits = element();
  const el = {...element(), clientWidth:1200, clientHeight:700, hidden:false,
    querySelector: selector => ({".paths":paths, ".markers":markers, ".earth-credits":credits})[selector],
  };
  class NativeBody {
    destroyed = 0;
    constructor(options = {}) { Object.assign(this, options); }
    destroy() { this.destroyed++; }
  }
  const C = {...libraries.Cesium,
    Sun:class extends NativeBody {}, Moon:class extends NativeBody {}, SkyAtmosphere:class {},
    Globe:class {
      tilesLoaded = true;
      tileLoadProgressEvent = {
        addEventListener(fn) { this.callback = fn; return () => { this.callback = null; }; },
      };
    },
    Scene:class {
      screenSpaceCameraController = {};
      fog = {};
      sunBloom = true;
      camera = {frustum:{}, right:new libraries.Cesium.Cartesian3(), positionCartographic:{height:20_000_000}};
      primitives = {items:[], add(item) { this.items.push(item); }};
      times = [];
      images = [];
      destroyed = 0;
      constructor(options) { this.options = options; scenes.push(this); }
      initializeFrame() {}
      render(time) {
        this.times.push(libraries.Cesium.JulianDate.toDate(time).getTime());
        const moon = this.moon;
        if (moon && !moon.imageRequested) {
          moon.imageRequested = true;
          // Native Material derives a Resource before requesting the image.
          C.Resource.createIfNeeded(moon.textureUrl).fetchImage().then(image => { moon.image = image; });
        }
        this.images.push(moon?.image);
      }
      // Cesium 1.148's Scene owns the Sun but leaves Moon disposal to its caller.
      destroy() { this.destroyed++; this.sun?.destroy(); }
    },
  };
  // Keep native Resource cloning; replace only its network boundary.
  C.Resource.prototype.fetchImage = function () {
    let resolve;
    const promise = new Promise(done => { resolve = done; });
    imageRequests.push({url:this.url, promise, resolve});
    return promise;
  };
  const frame = vm.createContext({
    Cesium:C, THREE:libraries.THREE, navigator:{onLine:false}, offlineImagery:false, devicePixelRatio:1,
    textures:{moon:moonTexture}, performance,
    document:{createElement:element},
    window:{
      addEventListener(name, fn) { listeners.set(name, fn); },
      removeEventListener(name, fn) { if (listeners.get(name) === fn) listeners.delete(name); },
    },
    ResizeObserver:class { observe() {} disconnect() {} },
    requestAnimationFrame(fn) { frames.set(++frameId, fn); return frameId; },
    cancelAnimationFrame(id) { frames.delete(id); },
  });
  for (const file of ["globe.js", "ephemeris.js", "cesium-globe.js", "space.js"])
    vm.runInContext(fs.readFileSync(path.join(assets, file), "utf8"), frame);
  frame.createEarthImagery = () => ({show:false});
  frame.blueMarbleFor = () => null;
  frame.createEarthLighting = () => ({uniforms:{}});
  return {frame, el, markers, scenes, frames, listeners, imageRequests};
}

test("celestial context is opt-in and stays outside selectable overlays", () => {
  for (const celestial of [undefined, false, true]) {
    const {frame, el, markers, scenes} = sceneHarness();
    const world = frame.createCesiumWorld(el, () => {}, false, celestial);
    const [surface] = scenes;
    if (celestial) {
      assert.ok(surface.sun instanceof frame.Cesium.Sun);
      assert.ok(surface.moon instanceof frame.Cesium.Moon);
      assert.equal(surface.moon.textureUrl.url, frame.textures.moon);
      assert.ok(surface.moon.textureUrl.url.startsWith("/assets/"));
      assert.ok(surface.sun.glowFactor >= 0 && surface.sun.glowFactor <= 0.2);
      assert.equal(surface.sunBloom, false);
      const maximumCameraDistance = 81 * frame.Cesium.Ellipsoid.WGS84.maximumRadius;
      assert.ok(surface.camera.frustum.far > 1.53e11 + maximumCameraDistance,
        "native sky depth includes the Sun and Moon from the farthest camera position");
    } else {
      assert.equal(surface.sun, undefined);
      assert.equal(surface.moon, undefined);
    }
    assert.equal(surface.primitives.items.length, 0, "native context creates no pickable primitives");
    assert.equal(world.scene.children.length, 0, "no app-owned Sun or Moon meshes");
    assert.equal(world.camera.far, 120, "celestial depth does not widen the spacecraft overlay");
    assert.equal(markers.children.length, 0, "no selectable body markers");
    assert.doesNotMatch(el.innerHTML, /Sun|Moon|data-id=/);
    world.destroy();
  }
});

test("space view sends Live and rewound replay UTC to native celestial rendering", () => {
  const {frame, el, scenes, frames} = sceneHarness();
  const view = frame.createSpaceView(el, {
    center:[22, -92], sats:[], celestial:true,
    layout:() => ({x:600, y:350, r:250}), change() {},
  });
  const [surface] = scenes;
  assert.ok(surface.sun && surface.moon, "space view forwards its celestial option");
  const live = Date.parse("2026-12-18T17:42:30Z");
  const replay = Date.parse("2026-12-12T08:15:00Z");
  const rewind = replay - 6 * 3600_000;
  for (const time of [live, replay, rewind]) view.paint(time);
  assert.deepEqual(surface.times, [live, replay, rewind]);
  // Refining imagery while paused must not advance the ephemerides to wall time.
  surface.globe.tileLoadProgressEvent.callback();
  for (const [id, refine] of frames) { frames.delete(id); refine(); }
  assert.equal(surface.times.at(-1), rewind);
  view.destroy();
});

test("a completed Moon image refreshes paused served and embedded views at the same UTC", async () => {
  for (const moonTexture of ["/assets/textures/moon.jpg?v=local", "data:image/jpeg;base64,embedded"]) {
    const {frame, el, scenes, frames, imageRequests} = sceneHarness({moonTexture});
    const world = frame.createCesiumWorld(el, () => {}, false, true);
    const [surface] = scenes;
    const time = Date.parse("2026-12-12T08:15:00Z");
    world.paint(time, {x:600, y:350}, 900);
    assert.equal(surface.globe.tilesLoaded, true);
    assert.equal(frames.size, 0, "globe refinement has already finished");
    const resource = surface.moon.textureUrl;
    assert.equal(resource.url, moonTexture);
    assert.equal(imageRequests.length, 1);
    assert.equal(imageRequests[0].url, moonTexture);
    const image = {width:256, height:128};
    imageRequests[0].resolve(image);
    await imageRequests[0].promise;
    assert.equal(frames.size, 1, "actual image completion schedules a paused redraw");
    for (const [id, refine] of frames) { frames.delete(id); refine(); }
    assert.deepEqual(surface.times, [time, time]);
    assert.equal(surface.images.at(-1), image);
    assert.equal(frames.size, 0, "loaded imagery does not start a continuous render loop");
    world.destroy();
  }
});

test("scene disposal owns the celestial resources and prevents later rendering", async () => {
  const {frame, el, scenes, frames, listeners, imageRequests} = sceneHarness();
  const world = frame.createCesiumWorld(el, () => {}, false, true);
  const [surface] = scenes;
  const moon = surface.moon, sun = surface.sun;
  const time = Date.parse("2026-12-18T17:42:30Z");
  world.paint(time, {x:600, y:350}, 900);
  const imageRequest = imageRequests[0];
  surface.globe.tileLoadProgressEvent.callback();
  assert.equal(frames.size, 1);
  world.destroy();
  assert.equal(surface.destroyed, 1);
  assert.equal(sun.destroyed, 1);
  assert.equal(moon.destroyed, 1, "renderer disposes the Moon outside Scene.destroy");
  assert.equal(surface.moon, undefined);
  assert.equal(frames.size, 0);
  assert.equal(listeners.size, 0);
  assert.equal(surface.globe.tileLoadProgressEvent.callback, null);
  imageRequest.resolve({width:256, height:128});
  await imageRequest.promise;
  assert.equal(frames.size, 0, "late Moon image completion cannot revive a disposed scene");
  const rendered = surface.times.length;
  world.paint(time + 3600_000, {x:600, y:350}, 900);
  assert.equal(surface.times.length, rendered);
  assert.equal(world.ready, false);
});
