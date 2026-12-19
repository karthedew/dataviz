// The pair is a diagram. Distances here are display units. Only the Earth
// orientation, Sun direction and light time are astronomical calculations.
function orientEarth(earth, sun) {
  // Rotate the subsolar meridian toward -X, then tilt the pole so that the
  // local normal at the subsolar latitude points directly toward the Sun.
  earth.rotation.set(0, -Math.PI / 2 - sun.lon * RAD, sun.lat * RAD, "ZYX");
}

function lightTime(au) {
  // JPL astrodynamic parameters, https://ssd.jpl.nasa.gov/astro_par.html
  const seconds = Math.round(au * 499.004783836);
  return `${Math.floor(seconds / 60)}m ${String(seconds % 60).padStart(2, "0")}s`;
}

function createSolarSystem(el, options) {
  // The paired diagram has its own scale. Only build a geographic scene
  // when someone actually opens Earth or centers a location.
  const pair = document.createElement("div");
  const globe = document.createElement("div");
  pair.className = globe.className = "solar-view";
  globe.hidden = true;
  el.append(pair, globe);
  el.dataset.ready = "true";
  const diagram = createSunDiagram(pair, options);
  if (!diagram.setMode) return diagram;
  let earth, active = diagram, clouds = true, time = Date.now();
  function setMode(mode) {
    pair.hidden = mode === "earth";
    globe.hidden = !pair.hidden;
    if (pair.hidden) {
      const sun = sunAt(time);
      earth ??= createSpaceView(globe, {
        ...options, solar: false, center: [sun.lat, sun.lon],
      });
      active = earth;
      earth.clouds(clouds);
    } else {
      active = diagram;
      diagram.setMode(mode);
      diagram.clouds(clouds);
    }
  }
  return {
    setMode,
    get earthView() { return earth; },
    paint(ms) { time = ms; active.paint(ms); },
    clouds(on) { clouds = on; active.clouds(on); },
    update() { active.update(); },
    reset() { active.reset(); },
    zoomBy(amount) { active.zoomBy(amount); },
    setView(lat, lon) { earth.setView(lat, lon); },
    destroy() { earth?.destroy(); diagram.destroy(); },
  };
}

function createSunDiagram(el, options) {
  const world = createSpaceScene(el, options.change);
  if (!world) return createGlobe(el, options);
  const { scene, camera, earth, load, update } = world;
  const V = THREE.Vector3;
  const solarMap = load("sun");
  const vertexShader = `
    varying vec3 point, eye;
    void main() {
      eye = (inverse(modelMatrix)*vec4(cameraPosition,1.)).xyz;
      point = position;
      gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);
    }`;
  const common = `
    varying vec3 point, eye;
    uniform sampler2D image;
    vec3 sampleSun(vec3 n) {
      return texture2D(image,vec2(.5+atan(n.x,n.z)/6.2831853,.5+asin(clamp(n.y,-1.,1.))/3.14159265)).rgb;
    }`;
  const sun = new THREE.Group();
  const uniforms = { image: { value: solarMap } };
  sun.add(
    new THREE.Mesh(
      new THREE.SphereGeometry(1, 192, 128),
      new THREE.ShaderMaterial({
        uniforms,
        vertexShader,
        fragmentShader:
          common +
          `
      void main() {
        vec3 n=normalize(point);
        float rim=1.-max(0.,dot(n,normalize(eye-point)));
        vec3 color=sampleSun(n)*vec3(1.25,1.13,.99);
        gl_FragColor=vec4(color+vec3(.35,.14,.03)*pow(rim,3.),1.);
      }`,
      }),
    ),
  );
  // The off-limb glow follows the brightness of the historical EUV texture.
  // Its shape never claims to localize a measured GOES event.
  sun.add(
    new THREE.Mesh(
      new THREE.SphereGeometry(3.7, 96, 64),
      new THREE.ShaderMaterial({
        uniforms,
        vertexShader,
        side: THREE.BackSide,
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
        fragmentShader:
          common +
          `
      void main() {
        vec3 ray=normalize(point-eye);
        vec3 closest=eye-dot(eye,ray)*ray;
        float d=max(0., length(closest)-1.);
        vec3 n=normalize(closest);
        vec3 limb=sampleSun(n);
        float haze=.57*exp(-3.6*d)+.43*exp(-22.*d);
        vec3 corona=vec3(1.,.32,.07)*haze*(.32+limb.r*limb.r)
          +vec3(1.,.45,.12)*exp(-65.*d)*limb.r;
        // Additive blending multiplies RGB by source alpha. Let the
        // faint outer halo fade to transparent over the page's star field.
        float glow=clamp(max(corona.r,max(corona.g,corona.b)),.00001,1.);
        gl_FragColor=vec4(corona/glow,glow);
      }`,
      }),
    ),
  );
  sun.position.x = -1.06;
  earth.position.x = 1.68;
  earth.scale.setScalar(0.37);
  // Both endpoints are inside the spheres so depth testing handles occlusion.
  const ray = new THREE.Line(
    new THREE.BufferGeometry().setFromPoints([sun.position, earth.position]),
    new THREE.LineDashedMaterial({
      color: 0xe7be8b,
      dashSize: 0.034,
      gapSize: 0.035,
      transparent: true,
      opacity: 0.58,
    }),
  );
  ray.computeLineDistances();
  scene.add(sun, ray);
  const center = new V();
  let mode = "pair",
    zoom = 1,
    yaw = 0,
    pitch = 0,
    drag;
  function reset() {
    zoom = 1;
    yaw = mode === "pair" ? -0.13 : 0;
    pitch = mode === "pair" ? 0.24 : 0;
    update();
  }
  function setMode(value) {
    mode = value;
    earth.visible = mode !== "sun";
    ray.visible = mode === "pair";
    reset();
  }
  function paint(ms) {
    if (!world.ready) return;
    const sunPos = world.sunlight(ms);
    orientEarth(earth, sunPos);
    const { w, h } = world;
    const focal = h / (2 * Math.tan((camera.fov * RAD) / 2));
    const pair = mode === "pair";
    const target = pair ? center : sun.position;
    const radius = pair ? 2.12 : 1;
    const pixels = Math.max(20, Math.min(w * 0.42, h * (pair ? 0.54 : 0.346)));
    let range = radius * Math.hypot(1, focal / (pixels * zoom));
    if (pair) range = Math.max(2.22, range);
    camera.position.setFromSphericalCoords(Math.min(range, 40), Math.PI / 2 - pitch, yaw).add(target);
    camera.lookAt(target);
    camera.setViewOffset(w, h, -Math.min(16, w * 0.03), h * 0.018, w, h);
    world.paint();
  }
  function zoomBy(amount) {
    zoom = clamp(zoom * Math.pow(1.22, amount), 0.36, 5);
    update();
  }
  el.onpointerdown = (e) => {
    drag = { x: e.clientX, y: e.clientY, yaw, pitch };
    el.setPointerCapture(e.pointerId);
  };
  el.onlostpointercapture = () => (drag = null);
  el.onpointermove = (e) => {
    if (!drag) return;
    yaw = drag.yaw - (e.clientX - drag.x) * 0.008;
    pitch = clamp(drag.pitch + (e.clientY - drag.y) * 0.008, -1.55, 1.55);
    update();
  };
  el.onwheel = (e) => {
    e.preventDefault();
    zoomBy(-clamp(e.deltaY / 100, -1, 1));
  };
  reset();
  return {
    update,
    paint,
    zoomBy,
    reset,
    setMode,
    clouds: world.clouds,
    destroy: world.destroy,
  };
}
