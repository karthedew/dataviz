// A WebGL scene for the illustrative Sun–Earth diagram. The Earth
// shader uses local coordinates so a scaled, rotated globe lights identically.
function createSpaceScene(el, change) {
  const canvas = document.createElement("canvas");
  // A transparent science viewport lets the page's sky continue behind
  // plots and controls. The orbital camera retains its rotating star sphere.
  const skyBehindPage = !!el.closest(".science");
  const gl = canvas.getContext("webgl2", { antialias: true, alpha: skyBehindPage });
  if (!gl) return null;
  canvas.className = "world";
  el.classList.add("perspective");
  el.innerHTML = '<canvas class="paths"></canvas><div class="markers"></div>';
  el.prepend(canvas);
  const paths = el.querySelector(".paths");
  const renderer = new THREE.WebGLRenderer({ canvas, context: gl, antialias: true, alpha: skyBehindPage });

  const scene = new THREE.Scene(),
    camera = new THREE.PerspectiveCamera(38, 1, 0.001, 110);
  if (!skyBehindPage) scene.background = new THREE.Color(0x050609);

  const materials = new Set(),
    texturesUsed = new Set();
  const loader = new THREE.TextureLoader();
  let disposed = false,
    ready = false,
    w = 0,
    h = 0;

  const refresh = () => {
    if (!disposed) update();
  };
  function load(name) {
    const t = loader.load(textures[name], refresh, undefined, () =>
      console.warn("Missing texture", name),
    );
    t.wrapS = THREE.RepeatWrapping;
    t.anisotropy = 4;
    texturesUsed.add(t);
    return t;
  }
  const normalShader = `varying vec3 n,eyePosition;
    void main(){n=position;eyePosition=(inverse(modelMatrix)*vec4(cameraPosition,1.)).xyz; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}`;
  const surface = new THREE.ShaderMaterial({
    uniforms: {
      day: { value: load("day") },
      night: { value: load("night") },
      clouds: { value: load("clouds") },
      water: { value: load("specular") },
      haze: { value: 0.78 },
      sun: { value: new THREE.Vector3(-0.61, 0.63, -0.48).normalize() },
    },
    vertexShader: normalShader,
    fragmentShader: `varying vec3 n,eyePosition;
       uniform sampler2D day,night,clouds,water;
       uniform float haze;
       uniform vec3 sun;
       void main(){
          vec3 N=normalize(n), eye=normalize(eyePosition-N);
          vec2 uv=vec2(.5+atan(N.x,N.z)/6.2831853,.5+asin(N.y)/3.14159265);
          float light=dot(N,sun), horizon=1.-max(0.,dot(N,eye));
          float sunlit=smoothstep(-.23,.23,light);
          float cloud=texture2D(clouds,uv).r*haze;
          float ocean=texture2D(water,uv).r;
          float shine=pow(max(dot(N,normalize(eye+sun)),0.),72.)*ocean;
          vec3 land=texture2D(day,uv).rgb;
          land=mix(land,land*vec3(.58,.86,.98)+vec3(.007,.037,.075),ocean);
          vec3 bright=mix(land+shine*.48,vec3(1.),min(cloud*1.35,1.))*(.56+.54*sqrt(max(0.,light)));
          vec3 dark=texture2D(night,uv).rgb*1.32+cloud*vec3(.029,.036,.052);
          vec3 color=mix(dark,bright,sunlit)+vec3(.09,.34,.68)*pow(horizon,5.)*(.48+.8*sunlit);
          gl_FragColor=vec4(color+vec3(.29,.48,.65)*pow(horizon,19.),1.);
       }`,
  });
  const globe = new THREE.Mesh(new THREE.SphereGeometry(1, 192, 128), surface);
  const earth = new THREE.Group();
  earth.add(globe);
  scene.add(earth);
  // Integrate a thin atmospheric rim around the visible limb.
  const air = new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    side: THREE.BackSide,
    blending: THREE.AdditiveBlending,
    vertexShader: normalShader,
    fragmentShader: `varying vec3 n,eyePosition;
    void main(){
      vec3 ray=normalize(n-eyePosition);
      float d=length(cross(ray,eyePosition));
      float a=exp(-100.*max(d-1.,0.));
      gl_FragColor=vec4(.19,.49,.98,a*.74);
    }`,
  });
  earth.add(new THREE.Mesh(new THREE.SphereGeometry(1.065, 160, 96), air));
  const sky = skyBehindPage ? null : new THREE.Mesh(
    new THREE.SphereGeometry(65, 64, 32),
    new THREE.ShaderMaterial({
      side: THREE.BackSide,
      depthWrite: false,
      uniforms: { starMap: { value: load("stars") } },
      vertexShader: normalShader,
      fragmentShader: `varying vec3 n,eyePosition; uniform sampler2D starMap;
       void main(){
         vec3 ray=normalize(n);
         vec2 uv=vec2(.46+atan(ray.x,ray.z)/6.2831853,.40+asin(ray.y)/3.14159265);
         vec3 stars=texture2D(starMap,uv).rgb;
         gl_FragColor=vec4(stars*.61+vec3(.01,.013,.021),1.);
       }`,
    }),
  );
  if (sky) {
    sky.renderOrder = -3;
    scene.add(sky);
  }

  const size = () => {
    if (!el.clientWidth || !el.clientHeight) return;
    w = el.clientWidth;
    h = el.clientHeight;
    const dpi = Math.min(devicePixelRatio || 1, 2);
    renderer.setPixelRatio(dpi);
    renderer.setSize(w, h, false);
    paths.width = w * dpi;
    paths.height = h * dpi;
    paths.getContext("2d").scale(dpi, dpi);
    camera.aspect = w / h;
    ready = true;
  };
  size();
  const observer = new ResizeObserver(() => {
    if (!disposed) {
      size();
      update();
    }
  });
  observer.observe(el);
  function update() {
    if (ready && !disposed) change();
  }

  function paint() {
    camera.updateMatrixWorld();
    sky?.position.copy(camera.position);
    renderer.render(scene, camera);
    el.dataset.ready = "true";
  }
  function clouds(enabled) {
    surface.uniforms.haze.value = enabled ? 0.78 : 0;
    update();
  }
  function sunlight(ms) {
    if (typeof sunAt !== "function" || !Number.isFinite(ms)) return;
    const sun = sunAt(ms);
    surface.uniforms.sun.value.set(sun.x, sun.y, sun.z);
    return sun;
  }
  function destroy() {
    disposed = true;

    observer.disconnect();
    scene.traverse((o) => {
      o.geometry?.dispose();
      if (o.material) materials.add(o.material);
    });
    materials.forEach((m) => m.dispose());
    texturesUsed.forEach((t) => t.dispose());
    renderer.dispose();
    renderer.forceContextLoss();
  }

  return {
    scene,
    camera,
    earth,
    paths,
    load,
    update,
    paint,
    sunlight,
    clouds,
    destroy,
    get ready() {
      return ready && !disposed;
    },
    get w() {
      return w;
    },
    get h() {
      return h;
    },
  };
}

// A perspective camera, Cesium and the vehicles share one Earth-fixed frame.
// Lengths are in Earth radii. The camera can orbit either Earth or a moving
// satellite, with an animated transition that stays outside the planet.
function createSpaceView(el, options) {
  const { center, layout, change, sats, position, visibleSatellite, scaleHeight } = options;
  const world = typeof Cesium !== "undefined" && createCesiumWorld(el, change, sats.length > 0, options.celestial);
  if (!world) return createGlobe(el, options);
  const { scene, camera, paths, update, clouds } = world;
  const V = THREE.Vector3,
    Q = THREE.Quaternion;
  let task;
  const up = new V(0, 0, 1);
  const direction = (lon, lat) =>
    new V(Math.cos(lon * RAD) * Math.cos(lat * RAD), Math.sin(lon * RAD) * Math.cos(lat * RAD), Math.sin(lat * RAD));
  const pointAt = (lon, lat, scale = 1) => {
    const p = Cesium.Cartesian3.fromDegrees(lon, lat, (scale - 1) * earthRadiusMeters);
    return new V(p.x, p.y, p.z).divideScalar(earthRadiusMeters);
  };
  let zoom = 1,
    [lat, lon] = center,
    tilt = 0,
    heading = 0,
    follow,
    flight,
    drag,
    yaw,
    pitch,
    distance;
  const view = {
    paths,
    project,
    focusPlace(lat, lon, level) {
      // Match the ground resolution of Web Mercator at this latitude.
      const pixel = 2 * Math.PI * Math.cos(clamp(lat, -85, 85) * RAD) / (256 * 2 ** level);
      setView(lat, lon, pixel * focalLength() * earthRadiusMeters / 1000, 0, 0);
    },
    // The ground resolution as a Web Mercator level lets a 2D map open at the same extent.
    camera() {
      const height = altitudeAtFit() / zoom;
      const span = 2 * Math.PI * Math.cos(clamp(lat, -85, 85) * RAD);
      return { lat, lon, tilt, heading, height_km: height * earthRadiusMeters / 1000,
        zoom: Math.log2(span * focalLength() / (256 * height)) };
    },
    placeView() {
      if (!world.ready || !camera.view || follow || flight) return;
      const distance = altitudeAtFit() / zoom;
      const scale = distance / focalLength();
      // Cull distant cities before projecting against the ellipsoid. Leave
      // room for the horizon when the camera is pitched toward the surface.
      const span = Math.min(180, scale * Math.hypot(world.w, world.h) / RAD * (tilt > 40 ? 12 : 2));
      const longitude = Math.abs(lat) + span >= 90 ? 180 : Math.min(180, span / Math.cos((Math.abs(lat) + span) * RAD));
      return {
        project,
        bounds: [lon - longitude, lat - span, lon + longitude, lat + span],
        // At global scale reserve space for satellite paths and readings.
        zoom: Math.log2(2 * Math.PI / (256 * scale)) - Math.min(1, distance),
        key: [lat, lon, zoom, heading, tilt, world.w, world.h, camera.view.offsetX, camera.view.offsetY,
          camera.position.length()].join(),
      };
    },
    paint,
    update,
    zoomBy,
    setView,
    orient,
    fit,
    reset,
    track: sats.length ? track : undefined,
    destroy,
    clouds,
    get following() {
      return follow;
    },
  };
  scene.add(new THREE.HemisphereLight(0xfffafa, 0xa8c2ec, 1.85));
  const key = new THREE.DirectionalLight(0xffedcc, 2.65);
  scene.add(key);
  const fleet = sats.map((s) => {
    const object = createSpacecraft(s);
    scene.add(object);
    return { s, object };
  });
  function animate() {
    if (!task)
      task = requestAnimationFrame(() => {
        task = null;
        update();
      });
  }
  function fly() {
    flight = matchMedia("(prefers-reduced-motion: reduce)").matches
      ? null
      : {
          start: performance.now(),
          from: camera.position.clone(),
          rotation: camera.quaternion.clone(),
        };
    update();
  }
  function track(sat) {
    if (!sat && !follow) return;
    follow = sat;
    el.classList.toggle("following", !!sat);
    if (sat) {
      const geo = position(sat)[2] > 30000;
      yaw = geo ? -0.213 : -0.32;
      pitch = geo ? -0.104 : -0.965;
      distance = 0.292;
    }
    fly();
  }
  function fit() {
    zoom = 1;
    tilt = heading = 0;
    fly();
  }
  function reset() {
    if (follow) {
      track(follow);
      return;
    }
    [lat, lon] = center;
    fit();
  }
  function orient(angle, bearing) {
    flight = null;
    tilt = clamp(angle, 0, 75);
    heading = (bearing % 360 + 360) % 360;
    update();
  }
  function setView(a, b, heightKm, angle = tilt, bearing = heading) {
    lat = clamp(a, -89.9, 89.9);
    lon = b - 360 * Math.round(b / 360);
    if (heightKm > 0) zoom = altitudeAtFit() / boundedAltitude(heightKm * 1000 / earthRadiusMeters);
    orient(angle, bearing);
  }
  // Local orthophotos can resolve sub-metre detail, much finer than Sentinel.
  const minimumHeight = typeof archiveTiles !== "undefined" && archiveTiles?.url ? 300 : 4500;
  const boundedAltitude = (value) => clamp(value, minimumHeight / earthRadiusMeters, 80);
  function pick(x, y) {
    const ray = new V(2 * x / world.w - 1, 1 - 2 * y / world.h, 0.5)
      .unproject(camera)
      .sub(camera.position)
      .normalize();
    const eye = camera.position.clone().multiplyScalar(earthRadiusMeters);
    const r = new Cesium.Ray(eye, ray);
    const surface = world.pick?.(r);
    if (surface) {
      const pos = Cesium.Cartographic.fromCartesian(surface);
      return [pos.latitude / RAD, pos.longitude / RAD];
    }
    const hit = Cesium.IntersectionTests.rayEllipsoid(r, Cesium.Ellipsoid.WGS84);
    if (!hit) return null;
    const pos = Cesium.Cartographic.fromCartesian(Cesium.Ray.getPoint(r, hit.start));
    return [pos.latitude / RAD, pos.longitude / RAD];
  }
  function zoomBy(d, pointer) {
    flight = null;
    if (follow) distance = clamp(distance * Math.pow(1.24, -d), 0.135, 12);
    else {
      const base = altitudeAtFit();
      const next = base / boundedAltitude(base / (zoom * Math.pow(1.65, d)));
      const focus = pointer && pick(...pointer);
      if (focus) {
        const t = 1 - zoom / next;
        lat = clamp(lat + (focus[0] - lat) * t, -89.9, 89.9);
        lon += (focus[1] - lon - 360 * Math.round((focus[1] - lon) / 360)) * t;
        lon -= 360 * Math.round(lon / 360);
      }
      zoom = next;
    }
    update();
  }
  const focalLength = () => world.h / (2 * Math.tan((camera.fov * RAD) / 2));
  const altitudeAtFit = () => Math.hypot(1, focalLength() / Math.max(1, layout().r)) - 1;
  el.onpointerdown = (e) => {
    if (e.isPrimary === false || (drag && drag.pointerId !== e.pointerId)) return;
    const control = e.target.closest("button, a");
    if (control && !control.classList.contains("craft")) return;
    e.preventDefault();
    const orbit = e.shiftKey || e.button === 2 || e.button === 1;
    drag = { pointerId: e.pointerId, x: e.clientX, y: e.clientY, lat, lon, yaw, pitch, tilt, heading, orbit };
    // Keep taps targeted at the satellite while its drag moves the camera.
    (control || el).setPointerCapture(e.pointerId);
  };
  el.oncontextmenu = (e) => {
    const control = e.target.closest("button, a");
    if (!control || control.classList.contains("craft")) e.preventDefault();
  };
  el.onpointerup = el.onpointercancel = el.onlostpointercapture = (e) => {
    if (drag?.pointerId === e.pointerId) drag = null;
  };
  el.onpointermove = (e) => {
    if (!drag || drag.pointerId !== e.pointerId) return;
    if (e.buttons === 0) { drag = null; return; }
    const dx = e.clientX - drag.x,
      dy = e.clientY - drag.y;
    flight = null;
    if (follow) {
      yaw = drag.yaw - dx * 0.006;
      pitch = clamp(drag.pitch + dy * 0.006, -1.48, 1.48);
      update();
    } else if (drag.orbit) {
      orient(drag.tilt - dy * 0.3, drag.heading + dx * 0.35);
    } else {
      const gain = Math.min(0.8, altitudeAtFit() / (zoom * focalLength() * RAD));
      const forward = dy / Math.cos(tilt * RAD);
      const cos = Math.cos(heading * RAD), sin = Math.sin(heading * RAD);
      const north = forward * cos + dx * sin;
      const east = forward * sin - dx * cos;
      setView(drag.lat + north * gain, drag.lon + east * gain / Math.max(0.05, Math.cos(drag.lat * RAD)));
    }
  };
  el.onwheel = (e) => {
    e.preventDefault();
    const craft = e.target.closest(".craft");
    if (!follow && craft && e.deltaY < 0) craft.click();
    else {
      const rect = el.getBoundingClientRect();
      zoomBy(-clamp(e.deltaY / 100, -1, 1), [e.clientX - rect.left, e.clientY - rect.top]);
    }
  };
  function frameFor(s) {
    const [lon, lat, km] = position(s);
    const normal = direction(lon, lat),
      east = direction(lon + 90, 0),
      north = new V().crossVectors(normal, east);
    return { normal, east, north, point: pointAt(lon, lat, scaleHeight(km)) };
  }
  // Orbit the terrain target in its local east/north/up frame. The range is
  // along the line of sight so rotating in place keeps the same feature size.
  function earthCamera(destination) {
    const range = altitudeAtFit() / zoom;
    const close = range * earthRadiusMeters < 1000000;
    const elevation = close ? world.elevation(lon, lat) : 0;
    const target = pointAt(lon, lat, 1 + elevation / earthRadiusMeters);
    const normal = direction(lon, lat), east = direction(lon + 90, 0);
    const ahead = new V().crossVectors(normal, east)
      .multiplyScalar(Math.cos(heading * RAD)).addScaledVector(east, Math.sin(heading * RAD));
    const sin = Math.sin(tilt * RAD), cos = Math.cos(tilt * RAD);
    destination.copy(target).addScaledVector(normal, range * cos).addScaledVector(ahead, -range * sin);
    if (close && tilt > 0) {
      // A ridge behind the target can be higher than the target itself.
      const eye = Cesium.Cartographic.fromCartesian(destination.clone().multiplyScalar(earthRadiusMeters));
      const floor = world.elevation(eye.longitude / RAD, eye.latitude / RAD) + 250;
      if (eye.height < floor) destination.addScaledVector(normal, (floor - eye.height) / earthRadiusMeters);
    }
    const vertical = ahead.multiplyScalar(cos).addScaledVector(normal, sin);
    options.onTerrainView?.({ tilt, heading, elevation, close });
    return { target, vertical };
  }
  function paint(ms, hideFleet = false) {
    if (!world.ready) return;
    const { w, h } = world;
    const { x, y } = layout();
    const focal = focalLength();
    const destination = new V();
    let target,
      vertical = up;
    if (follow) {
      const { normal, east, north, point } = frameFor(follow);
      target = point;
      const out = normal.multiplyScalar(Math.cos(yaw)).addScaledVector(east, Math.sin(yaw));
      destination
        .copy(point)
        .addScaledVector(out, distance * Math.cos(pitch))
        .addScaledVector(north, distance * Math.sin(pitch));
      vertical = north.clone().multiplyScalar(Math.cos(pitch)).addScaledVector(out, -Math.sin(pitch));
      // Stop before the camera enters Earth or passes underneath a low orbiter.
      const offset = destination.clone().sub(target).normalize();
      const b = target.dot(offset),
        c = target.lengthSq() - 1.016 ** 2;
      if (b < 0 && b * b > c) {
        const limit = -b - Math.sqrt(b * b - c);
        destination.copy(target).addScaledVector(offset, Math.min(distance, limit));
      }
    } else {
      ({ target, vertical } = earthCamera(destination));
    }
    const aim = new Q().setFromRotationMatrix(new THREE.Matrix4().lookAt(destination, target, vertical));
    camera.setViewOffset(w, h, w / 2 - x, h / 2 - y, w, h);
    if (flight) {
      const u = clamp((performance.now() - flight.start) / 1550, 0, 1);
      const f = u * u * (3 - 2 * u);
      const from = flight.from.clone().normalize(),
        to = destination.clone().normalize();
      const delta = new Q().setFromUnitVectors(from, to);
      const partial = new Q().slerp(delta, f);
      camera.position
        .copy(from)
        .applyQuaternion(partial)
        .multiplyScalar(THREE.MathUtils.lerp(flight.from.length(), destination.length(), f));
      camera.quaternion.copy(partial).multiply(flight.rotation).slerp(aim, f);
      if (u === 1) flight = null;
      else animate();
    } else {
      camera.position.copy(destination);
      camera.quaternion.copy(aim);
    }
    camera.updateMatrixWorld();

    key.position.copy(camera.position).normalize().addScaledVector(up, 0.7);
    for (const { s, object } of fleet) {
      object.visible = !hideFleet && visibleSatellite(s);
      if (!object.visible) continue;
      const { point, east, north, normal } = frameFor(s);
      object.position.copy(point);
      object.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(east, north, normal));
      object.rotateY(0.18);
      object.rotateX(0.24);
      object.rotateZ(-0.18);
      const apparent = point.distanceTo(camera.position) / focal;
      // Models are deliberately enlarged for identification. Keep a small
      // minimum target size at overview distance and true perspective up close.
      object.scale.setScalar(
        Math.max(
          follow === s ? Math.min(0.094, apparent * Math.min(w * 0.7, h * 0.77)) : 0.094,
          apparent * (follow ? 4 : 23),
        ),
      );
    }
    world.paint(ms, { x, y }, focal);
  }
  // Project the map/track overlay with the identical camera matrix. Reject any
  // ray segment whose interior passes through the WGS84 ellipsoid.
  function project(lon, lat, scale = 1) {
    const { w, h } = world;
    const ground = scale === 1 && world.nearGround;
    const p = pointAt(lon, lat, scale);
    if (ground) {
      if (p.distanceToSquared(camera.position) > 0.65 ** 2) return { visible: false };
      p.addScaledVector(direction(lon, lat), world.elevation(lon, lat) / earthRadiusMeters);
    }
    const start = p.clone().multiply(axes);
    const ray = camera.position.clone().multiply(axes).sub(start);
    const t = clamp(-start.dot(ray) / ray.lengthSq(), 0, 1);
    const visible = start.addScaledVector(ray, t).lengthSq() >= 1 - 1e-11;
    const ndc = p.clone().project(camera);
    const x = ((1 + ndc.x) * w) / 2, y = ((1 - ndc.y) * h) / 2;
    if (!visible || ndc.z < -1 || ndc.z > 1) return { x, y, visible: false };
    if (ground && tilt && x >= 0 && x <= w && y >= 0 && y <= h) {
      const origin = camera.position.clone().multiplyScalar(earthRadiusMeters);
      const sight = p.sub(camera.position);
      const depth = sight.length() * earthRadiusMeters;
      const hit = world.pick(new Cesium.Ray(origin, sight.normalize()));
      if (hit && Cesium.Cartesian3.distance(origin, hit) < depth - 50) return { x, y, visible: false };
    }
    return { x, y, visible: true };
  }
  const axes = new V(1, 1, earthRadiusMeters / Cesium.Ellipsoid.WGS84.minimumRadius);
  function destroy() {
    cancelAnimationFrame(task);
    world.destroy();
  }
  return view;
}
