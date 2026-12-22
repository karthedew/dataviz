// Cesium owns the WGS84 surface, imagery quadtree and tile cache. The same
// perspective and Earth-fixed coordinates drive the spacecraft and 2D paths.
function createEarthImagery(globe, C) {
  const base = new C.SingleTileImageryProvider({
    url: textures.day, tileWidth: 4096, tileHeight: 2048,
  });
  globe.imageryLayers.addImageryProvider(base);
  // The first layer is the one affected by network changes. Local detail
  // stays visible above the global mosaic across connectivity transitions.
  const layers = earthLayers.map(config => addEarthLayer(globe, C, config));
  return layers[0] || null;
}

// Keep the permanent polar texture below the monthly Web Mercator mosaic.
// The online and regional providers retain their caches across a month change.
function seasonalSurface(globe, C) {
  let current = null, layer;
  return time => {
    const source = blueMarbleFor(time);
    if (source === current) return;
    if (layer) globe.imageryLayers.remove(layer);
    current = source;
    layer = source && addEarthLayer(globe, C, source, 1);
  };
}

function addEarthLayer(globe, C, config, index) {
  const online = config === earthTiles;
  // Keep the global low levels local. A global minimumLevel of 5 would ask
  // Cesium for hundreds of root tiles, even when most of Earth is hidden.
  const empty = document.createElement("canvas");
  empty.width = empty.height = 1;
  const credit = new C.Credit(config.credit, true);
  const credits = online ? [credit, new C.Credit(terrainCredit, true)] : [credit];
  class DetailImagery extends C.UrlTemplateImageryProvider {
    requestImage(x, y, level, request) {
      if (level < config.minZoom) return Promise.resolve(empty);
      return super.requestImage(x, y, level, request);
    }
    getTileCredits(x, y, level) {
      return level < config.minZoom ? undefined : credits;
    }
  }
  const source = new DetailImagery({
    url: config.url,
    maximumLevel: config.maxZoom,
    rectangle: config.bounds ? C.Rectangle.fromDegrees(...config.bounds) : undefined,
    enablePickFeatures: false,
    tilingScheme: new C.WebMercatorTilingScheme(),
  });
  // Failed tiles fall through to their best available parent or Blue Marble.
  source.errorEvent.addEventListener((error) => { error.retry = false; });
  const detail = new C.ImageryLayer(source, {
    minimumTerrainLevel: Math.max(0, config.minZoom - 1),
    show: !online || navigator.onLine,
  });
  globe.imageryLayers.add(detail, index);
  return detail;
}

// Globe materials blend over imagery. Use global geodetic normals for the
// cloud and night textures, since the material's UVs restart in each tile.
// Cesium tests the entire GLSL string (including comments) for "slope" or
// "normalEC" and disables those materials on heightmaps without vertex normals.
function createEarthLighting(C) {
  return new C.Material({
    fabric: {
      type: "OrbitalEarth",
      uniforms: {
        nightMap: textures.night,
        cloudMap: textures.clouds,
        daylight: new C.Cartesian3(1, 0, 0),
        cloudOpacity: 0.84,
        overview: 1.0,
        haze: 0.0,
      },
      source: `czm_material czm_getMaterial(czm_materialInput inputData) {
        czm_material m = czm_getDefaultMaterial(inputData);
        vec3 eye = czm_inverseViewRotation * inputData.positionToEyeEC;
        vec3 pos = czm_viewerPositionWC - eye;
        vec3 n = normalize(pos * vec3(1.0, 1.0, 1.006739497));
        vec2 uv = czm_ellipsoidTextureCoordinates(n);
        float light = dot(n, daylight);
        float day = smoothstep(-0.19, 0.19, light);
        float cloud = min(texture(cloudMap, uv).r * cloudOpacity * 1.28, 1.0);
        vec3 dark = texture(nightMap, uv).rgb * 1.32 + cloud * vec3(0.026, 0.039, 0.065);
        float rim = pow(1.0 - clamp(dot(n,normalize(eye)), 0.0, 1.0), 5.0);
        float shadow = 0.37 * (1.0 - sqrt(max(0.0, light)));
        float alpha = mix(1.0, mix(shadow, 1.0, cloud), day);
        vec3 bright = vec3(cloud * (1.0 - shadow));
        vec3 tint = mix(dark, bright, day);
        float edge = rim * 0.64;
        tint = mix(tint, vec3(0.25, 0.56, 0.96), edge);
        alpha = mix(alpha, 1.0, edge);
        // A cartographic light from the northwest separates ridges even
        // where the source image is saturated by snow. Compute triangle
        // normals in eye-relative coordinates to retain metre precision.
        vec3 facet = normalize(cross(dFdx(eye), dFdy(eye)));
        vec3 east = normalize(vec3(-n.y, n.x, 0.0));
        vec3 northwest = (cross(n, east) - east) * 0.707107;
        float relief = dot(n, facet) - dot(northwest, facet);
        float shade = haze * 0.46 * smoothstep(0.82, 1.5, relief);
        // Aerial perspective separates the more distant ridgelines.
        float mist = haze * smoothstep(15000.0, 160000.0, length(eye));
        shade *= 1.0 - mist;
        m.alpha = alpha * overview + mist + shade;
        m.diffuse = (tint * overview + vec3(0.63, 0.76, 0.9) * mist +
                     vec3(0.04, 0.07, 0.12) * shade) / max(m.alpha, 0.001);
        return m;
      }`,
    },
  });
}

// A Studio view has an opaque origin on this same host. Cesium compares hosts only,
// so ask for CORS explicitly, or WebGL refuses every served texture.
function requestCorsImages(C) {
  if (globalThis.origin !== "null" || requestCorsImages.done) return;
  requestCorsImages.done = true;
  const { createImage } = C.Resource._Implementations;
  C.Resource._Implementations.createImage = (request, _, ...rest) => createImage(request, true, ...rest);
}

function createCesiumWorld(el, change, withFleet, celestial = false) {
  const C = Cesium;
  requestCorsImages(C);
  const canvas = document.createElement("canvas");
  if (!canvas.getContext("webgl2", { alpha: true, antialias: false })) return null;
  canvas.className = "world";
  el.innerHTML = '<canvas class="paths"></canvas><div class="markers"></div><div class="earth-credits"></div>';
  const paths = el.querySelector(".paths");
  el.prepend(canvas);
  const surface = new C.Scene({
    canvas,
    creditContainer: el.querySelector(".earth-credits"),
    creditViewport: el,
    contextOptions: { webgl: { alpha: true, antialias: false } },
    scene3DOnly: true,
    orderIndependentTranslucency: false,
    msaaSamples: 1,
  });
  surface.screenSpaceCameraController.enableInputs = false;
  // The shared camera handles clearance for both the overlay and the globe.
  surface.screenSpaceCameraController.enableCollisionDetection = false;
  surface.backgroundColor = C.Color.TRANSPARENT;
  surface.highDynamicRange = false;
  surface.fog.enabled = false;
  const globe = surface.globe = new C.Globe(C.Ellipsoid.WGS84);
  let terrain = !offlineImagery && navigator.onLine && createEarthTerrain(C);
  if (terrain) globe.terrainProvider = terrain.provider;
  globe.showWaterEffect = false;
  globe.showGroundAtmosphere = false;
  globe.baseColor = C.Color.fromCssColorString("#102541");
  globe.maximumScreenSpaceError = 1.6;
  surface.skyAtmosphere = new C.SkyAtmosphere();
  if (celestial) {
    // Native sky bodies use render(frameTime) for their Earth-fixed positions,
    // true sizes and lunar phase. They never enter the selectable fleet.
    surface.sun = new C.Sun();
    surface.sun.glowFactor = 0.15;
    surface.sunBloom = false;
    // Moon forwards this Resource to its image material. Refresh a paused
    // scene after decoding either a served URL or a standalone data URL.
    class MoonTexture extends C.Resource {
      clone(result) {
        return super.clone(result || new MoonTexture({ url: this.url }));
      }
      fetchImage(options) {
        const request = super.fetchImage(options);
        request?.then(queueRefinement, () => {});
        return request;
      }
    }
    surface.moon = new C.Moon({ textureUrl: new MoonTexture({ url: textures.moon }) });
    // Native sky rendering still uses the camera's logarithmic depth limit.
    // Keep real lunar/solar distances visible even at the widest Earth view.
    surface.camera.frustum.far = 2e11;
  }
  const detail = createEarthImagery(globe, C);
  const updateSeason = seasonalSurface(globe, C);
  const material = globe.material = createEarthLighting(C);

  // The model overlay only exists in notebooks with spacecraft. A depth-only
  // ellipsoid prevents objects on the far side from drawing through Earth.
  const camera = new THREE.PerspectiveCamera(38, 1, 0.00001, 120);
  const scene = new THREE.Scene();
  let renderer;
  if (withFleet) {
    renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true });
    renderer.domElement.className = "spacecraft";
    paths.before(renderer.domElement);
    el.classList.add("perspective");
    const mask = new THREE.Mesh(
      new THREE.SphereGeometry(1, 192, 128),
      new THREE.MeshBasicMaterial({ colorWrite: false }),
    );
    mask.scale.z = C.Ellipsoid.WGS84.minimumRadius / earthRadiusMeters;
    mask.renderOrder = -1;
    scene.add(mask);
  }
  let w, h, dpi, disposed = false, pending, instant;
  const frameTime = new C.JulianDate();
  const forward = new THREE.Vector3(), up = new THREE.Vector3();
  function size() {
    if (!el.clientWidth || !el.clientHeight) return;
    w = el.clientWidth;
    h = el.clientHeight;
    dpi = Math.min(devicePixelRatio || 1, 2);
    paths.width = Math.round(w * dpi);
    paths.height = Math.round(h * dpi);
    paths.getContext("2d").setTransform(dpi, 0, 0, dpi, 0, 0);
    renderer?.setPixelRatio(dpi);
    renderer?.setSize(w, h, false);
    camera.aspect = w / h;
  }
  function update() {
    if (!disposed && w && h) change();
  }
  function connectivity() {
    if (offlineImagery) return;
    detail.show = navigator.onLine;
    if (terrain) terrain.destroy();
    terrain = navigator.onLine && createEarthTerrain(C);
    globe.terrainProvider = terrain ? terrain.provider : new C.EllipsoidTerrainProvider();
    update();
  }
  function elevation(lon, lat) {
    if (!terrain) return 0;
    return Math.max(0, globe.getHeight(C.Cartographic.fromDegrees(lon, lat)) ?? 0);
  }
  function pick(ray) {
    return terrain && globe.pick(ray, surface);
  }
  // While paused, let Cesium refine independently. Refresh the camera and
  // ground overlays as new terrain arrives, including the last refinement.
  let nextRefresh = 0, nearGround = false, refining = false;
  function refine() {
    pending = undefined;
    if (disposed || el.hidden || instant === undefined) return;
    if (nearGround && refining && (globe.tilesLoaded || performance.now() >= nextRefresh)) {
      update();
      return;
    }
    surface.initializeFrame();
    surface.render(frameTime);
    // Cesium has no tiles pending before its base image arrives. Wait for both.
    const based = globe.imageryLayers?.get(0)?.ready;
    el.dataset.settled = String(!!(based && globe.tilesLoaded && globe._surface?._tilesToRender.length));
    if (!globe.tilesLoaded) {
      refining = true;
      queueRefinement();
    }
  }
  function queueRefinement() {
    if (!pending && !disposed && !el.hidden) pending = requestAnimationFrame(refine);
  }
  const progress = globe.tileLoadProgressEvent.addEventListener(queueRefinement);
  const resize = new ResizeObserver(() => {
    if (disposed) return;
    size();
    update();
  });
  size();
  resize.observe(el);
  window.addEventListener("online", connectivity);
  window.addEventListener("offline", connectivity);

  // The UI shifts Earth to make room for the mission panel. Use a centered,
  // overscanned viewport so all of Cesium's depth partitions use exactly the
  // same optical axis as the overlay, even when their near planes differ.
  function viewport(x, y, focal) {
    const width = 2 * Math.max(x, w - x);
    const height = 2 * Math.max(y, h - y);
    const pixelsX = Math.round(width * dpi), pixelsY = Math.round(height * dpi);
    if (canvas.width !== pixelsX || canvas.height !== pixelsY) {
      canvas.width = pixelsX;
      canvas.height = pixelsY;
      canvas.style.width = width + "px";
      canvas.style.height = height + "px";
    }
    canvas.style.left = x - width / 2 + "px";
    canvas.style.top = y - height / 2 + "px";
    const frustum = surface.camera.frustum;
    frustum.aspectRatio = width / height;
    frustum.fov = 2 * Math.atan(Math.max(width, height) / (2 * focal));
  }

  function paint(ms, { x, y }, focal) {
    if (disposed || !w || !h || el.hidden) return;
    const time = Number.isFinite(ms) ? ms : Date.now();
    if (time !== instant) {
      instant = time;
      updateSeason(time);
      C.JulianDate.fromDate(new Date(time), frameTime);
      const sun = sunAt(time);
      material.uniforms.daylight = new C.Cartesian3(sun.z, sun.x, sun.y);
    }
    const eye = surface.camera;
    viewport(x, y, focal);
    camera.getWorldDirection(forward);
    up.set(0, 1, 0).applyQuaternion(camera.quaternion);
    const p = camera.position;
    eye.position = new C.Cartesian3(p.x * earthRadiusMeters, p.y * earthRadiusMeters, p.z * earthRadiusMeters);
    eye.direction = new C.Cartesian3(forward.x, forward.y, forward.z);
    eye.up = new C.Cartesian3(up.x, up.y, up.z);
    C.Cartesian3.cross(eye.direction, eye.up, eye.right);
    // Static clouds and night lights would obscure close-up Sentinel imagery.
    const height = eye.positionCartographic.height;
    nearGround = height < 750000;
    material.uniforms.overview = clamp((height - 900000) / 3600000, 0, 1);
    material.uniforms.haze = 0.8 * clamp((45000 - height) / 30000, 0, 1);
    if (pending) cancelAnimationFrame(pending);
    refining = false;
    nextRefresh = performance.now() + 150;
    refine();
    renderer?.render(scene, camera);
    el.dataset.ready = "true";
  }
  function clouds(enabled) {
    material.uniforms.cloudOpacity = enabled ? 0.84 : 0;
    update();
  }
  function destroy() {
    disposed = true;
    cancelAnimationFrame(pending);
    progress();
    resize.disconnect();
    window.removeEventListener("online", connectivity);
    window.removeEventListener("offline", connectivity);
    if (terrain) terrain.destroy();
    // Cesium 1.148 releases the Sun with Scene, but not the Moon.
    surface.moon = surface.moon?.destroy();
    surface.destroy();
    if (renderer) {
      scene.traverse((obj) => {
        obj.geometry?.dispose();
        obj.material?.dispose();
      });
      renderer.dispose();
      renderer.forceContextLoss();
    }
  }
  return {
    scene, camera, paths, update, paint, clouds, destroy, elevation, pick,
    get nearGround() { return nearGround; },
    get ready() { return !disposed && !!w && !!h; },
    get w() { return w; },
    get h() { return h; },
  };
}
