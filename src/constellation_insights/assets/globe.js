// Orthographic ray/sphere intersection. The projected overlay uses the inverse
// of the exact same camera transform as the texture lookup in the shader.
const RAD = Math.PI / 180;
const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
// Model units are multiples of the WGS84 equatorial radius.
const earthRadiusMeters = 6378137;
function orbitRadius(km, trueScale) {
  return 1 + (trueScale ? km / (earthRadiusMeters / 1000) : 0.41 * Math.pow(km / 35786, 0.24));
}

// Rotate the Earth-fixed vector into the camera's east, north, outward basis.
// Camera angles here are radians, as in both surface renderers.
function orthographicSun(ms, lon, lat) {
  if (typeof sunAt !== "function" || !Number.isFinite(ms)) {
    // Preserve the illustrative side light for older standalone exports.
    const length = Math.hypot(-0.69, 0.62, 0.5);
    return [-0.69 / length, 0.62 / length, 0.5 / length];
  }
  const { x, y, z } = sunAt(ms);
  const forward = x * Math.sin(lon) + z * Math.cos(lon);
  return [
    x * Math.cos(lon) - z * Math.sin(lon),
    y * Math.cos(lat) - forward * Math.sin(lat),
    y * Math.sin(lat) + forward * Math.cos(lat),
  ];
}

const surfaceShader = `
precision highp float;
uniform sampler2D albedo, night, clouds, water;
uniform vec2 origin, camera;
uniform vec3 light;
uniform float radius, cloudOpacity;
uniform bool solar;
const float PI = 3.14159265;
void main() {
    vec2 xy = (gl_FragCoord.xy-origin)/radius;
    float d = length(xy);
    float rim = max(0.,d-1.);
    if (d>1.45) discard;
    vec3 n = vec3(xy,sqrt(max(0.,1.-dot(xy,xy)))) / max(1.,d);
    float c = cos(camera.y), s = sin(camera.y);
    vec2 uv = vec2(fract(.5+(camera.x+atan(n.x,n.z*c-n.y*s))/(2.*PI)),
                   .5-asin(clamp(n.y*c+n.z*s,-1.,1.))/PI);
    vec3 day = texture2D(albedo,uv).rgb;
    float face = 1.-smoothstep(1.-1./radius,1.+1./radius,d);
    if (solar) {
        float rays = texture2D(albedo,uv+vec2(.002*rim,.001*rim)).r;
        float fire = exp(-rim*(12.-7.*rays));
        vec3 glow = vec3(1.,.32,.04)*(fire*.52+exp(-rim*52.));
        gl_FragColor=vec4(mix(glow, day*vec3(1.25,1.12,.96)+vec3(.18,.025,.0)*pow(d,5.),face),max(face,fire));
        return;
    }
    float incidence = dot(n,light);
    float sun = smoothstep(-.23,.23,incidence);
    float edge = 1.-n.z;
    float vapor = texture2D(clouds,uv).r*cloudOpacity;
    float sea = texture2D(water,uv).r;
    vec3 halfDir = vec3(0.,0.,1.)+light;
    float spec = pow(max(0.,dot(n,halfDir)/max(.0001,length(halfDir))),54.)*sea;
    vec3 land = mix(day*vec3(.97,1.05,1.13),day*vec3(.4,.71,.95)+vec3(.008,.057,.15),sea);
    land += vec3(.42,.50,.49)*spec;
    vec3 lit = mix(land,vec3(.98,.986,1.),min(1.,vapor*1.26));
    lit *= .67 + .50*max(0.,incidence);
    vec3 dark = texture2D(night,uv).rgb * vec3(1.42,1.25,1.05);
    dark += vec3(.001,.012,.045)+vapor*vec3(.036,.065,.10);
    vec3 color = mix(dark,lit,sun);
    color += (vec3(.035,.24,.63)*pow(edge,1.8)+vec3(.35,.62,1.)*pow(edge,9.))*(.5+.66*sun);
    float halo = exp(-rim*15.)*.36+exp(-rim*86.)*.81;
    vec3 air = mix(vec3(.035,.36,.94),vec3(.52,.88,1.),exp(-rim*150.));
    gl_FragColor = vec4(mix(air,color,face),mix(halo*(.44+.65*sun),1.,face));
}`;

function renderer(canvas, images, solar) {
  const gl = canvas.getContext("webgl", { premultipliedAlpha: false, alpha: true, antialias: false });
  if (!gl) return cpuRenderer(canvas, images, solar);
  const program = gl.createProgram();
  const compile = (type, source) => {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(shader));
    gl.attachShader(program, shader);
  };
  compile(gl.VERTEX_SHADER, "attribute vec2 p; void main(){gl_Position=vec4(p,0.,1.);}");
  compile(gl.FRAGMENT_SHADER, surfaceShader);
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(program));
  gl.useProgram(program);
  const loc = (name) => gl.getUniformLocation(program, name);
  const p = gl.getAttribLocation(program, "p");
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  gl.enableVertexAttribArray(p);
  gl.vertexAttribPointer(p, 2, gl.FLOAT, false, 0, 0);
  gl.uniform1i(loc("solar"), solar);
  for (const [i, key] of ["albedo", "night", "clouds", "water"].entries()) {
    const image = images[{ albedo: solar ? "sun" : "day", water: "specular" }[key] || key];
    if (!image) continue;
    gl.activeTexture(gl.TEXTURE0 + i);
    gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
    for (const dir of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T])
      gl.texParameteri(gl.TEXTURE_2D, dir, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
    if (!(image.width & (image.width - 1)) && !(image.height & (image.height - 1))) {
      gl.generateMipmap(gl.TEXTURE_2D);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    }
    gl.uniform1i(loc(key), i);
  }
  return (x, y, r, lon, lat, clouds, light) => {
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.uniform2f(loc("origin"), x, canvas.height - y);
    gl.uniform2f(loc("camera"), lon, lat);
    gl.uniform3fv(loc("light"), light);
    gl.uniform1f(loc("radius"), r);
    gl.uniform1f(loc("cloudOpacity"), clouds);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  };
}

// A reduced-resolution software projection for browsers without WebGL.
function cpuRenderer(canvas, images, solar) {
  const ctx = canvas.getContext("2d");
  const tmp = document.createElement("canvas");
  tmp.width = 2048;
  tmp.height = 1024;
  const tc = tmp.getContext("2d", { willReadFrequently: true });
  function pixels(img) {
    tc.drawImage(img, 0, 0, 2048, 1024);
    return tc.getImageData(0, 0, 2048, 1024).data;
  }
  const day = pixels(images.day || images.sun),
    clouds = solar ? null : pixels(images.clouds);
  const night = solar ? null : pixels(images.night);
  tmp.width = tmp.height = 780;
  const img = tc.createImageData(780, 780);
  // During replay the light moves much more often than the camera. Cache
  // texture indices so a clock tick need not repeat the inverse projection.
  const texels = new Int32Array(780 * 780);
  let lastLon, lastLat;
  return (cx, cy, r, lon, lat, amount, [lx, ly, lz]) => {
    const moved = lastLon !== lon || lastLat !== lat;
    lastLon = lon;
    lastLat = lat;
    const c = Math.cos(lat),
      s = Math.sin(lat);
    for (let i = 0; i < 780 * 780; i++) {
      const x = ((i % 780) - 390) / 390,
        y = (390 - Math.floor(i / 780)) / 390;
      const z2 = 1 - x * x - y * y;
      if (z2 < 0) continue;
      const z = Math.sqrt(z2);
      if (moved) {
        const v = 0.5 - Math.asin(clamp(y * c + z * s, -1, 1)) / Math.PI;
        const u = 0.5 + (lon + Math.atan2(x, z * c - y * s)) / (2 * Math.PI);
        texels[i] =
          (Math.floor((u - Math.floor(u)) * 2048) + 2048 * Math.min(1023, Math.floor(v * 1024))) * 4;
      }
      const k = texels[i];
      const t = clamp((lx * x + ly * y + lz * z + 0.23) / 0.46, 0, 1);
      const f = t * t * (3 - 2 * t);
      for (let a = 0; a < 3; a++) {
        img.data[i * 4 + a] = solar
          ? day[k + a] * 1.16
          : (day[k + a] + clouds[k] * amount * 0.84) * f +
            night[k + a] * (1 - f) +
            [12, 85, 195][a] * (1 - z) ** 2;
      }
      img.data[i * 4 + 3] = 255;
    }
    tc.putImageData(img, 0, 0);
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.shadowBlur = 38;
    ctx.shadowColor = solar ? "#ff7837" : "#3598ff";
    ctx.drawImage(tmp, cx - r, cy - r, 2 * r, 2 * r);
  };
}

function starField(canvas, w, h, dpi, sky) {
  canvas.width = w * dpi;
  canvas.height = h * dpi;
  const ctx = canvas.getContext("2d");
  ctx.scale(dpi, dpi);
  if (sky?.naturalWidth) {
    const width = Math.max(w, h * 2);
    ctx.globalAlpha = 0.56;
    ctx.drawImage(sky, w - width, (h - width / 2) * 0.65, width, width / 2);
    return;
  }
  let seed = 213;
  const rand = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  for (let i = 0; i < (w * h) / 410; i++) {
    const x = rand() * w,
      y = rand() * h,
      b = rand() ** 5;
    ctx.fillStyle = `rgba(188,218,255,${0.12 + b * 0.69})`;
    ctx.beginPath();
    ctx.arc(x, y, 0.3 + 0.65 * b, 0, 7);
    ctx.fill();
    if (b > 0.974) {
      ctx.fillStyle = "rgba(144,195,255,.2)";
      ctx.fillRect(x - 2.5, y, 5, 0.55);
      ctx.fillRect(x, y - 2.5, 0.55, 5);
    }
  }
}

function createGlobe(el, { center, solar, layout, change }) {
  el.innerHTML =
    '<canvas class="stars"></canvas><canvas class="world"></canvas><canvas class="paths"></canvas><div class="markers"></div>';
  const [stars, canvas, paths] = el.querySelectorAll("canvas");
  let [lat, lon] = center,
    zoom = 1,
    draw,
    x,
    y,
    r,
    drag,
    clouds = 0.87;
  let dpi = Math.min(window.devicePixelRatio || 1, 2);
  let instant = null,
    dirty = true;
  function paint(ms = instant) {
    const next = !solar && Number.isFinite(ms) ? ms : null;
    if (!dirty && instant === next) return;
    instant = next;
    if (disposed || !draw || !r) return;
    const light = orthographicSun(instant, lon * RAD, lat * RAD);
    draw(x * dpi, y * dpi, r * dpi, lon * RAD, lat * RAD, clouds, light);
    dirty = false;
  }
  const update = () => {
    const geom = layout();
    x = geom.x;
    y = geom.y;
    r = geom.r * zoom;
    dirty = true;
    change();
    if (dirty) paint(); // Older callers only redraw overlays in change().
  };
  const images = {};
  let disposed = false;
  Promise.all(
    Object.entries(textures)
      .filter(([name]) => name === "stars" || solar === (name === "sun"))
      .map(async ([name, url]) => {
        const img = (images[name] = new Image());
        img.src = url;
        await img.decode();
      }),
  )
    .then(() => {
      if (disposed) return;
      if (!el.closest(".science")) starField(stars, el.clientWidth, el.clientHeight, dpi, images.stars);
      draw = renderer(canvas, images, solar);
      update();
      el.dataset.ready = el.dataset.settled = "true";
    })
    .catch((err) => {
      console.error(err);
      el.insertAdjacentHTML("beforeend", '<p class="notice">Unable to load globe imagery.</p>');
    });
  const resize = new ResizeObserver(() => {
    const w = el.clientWidth,
      h = el.clientHeight;
    if (!w || !h) return;
    for (const layer of [canvas, paths]) {
      layer.width = w * dpi;
      layer.height = h * dpi;
    }
    paths.getContext("2d").scale(dpi, dpi);
    if (!el.closest(".science")) starField(stars, w, h, dpi, images.stars);
    update();
  });
  resize.observe(el);
  const setView = (a, b) => {
    lat = clamp(a, -89, 89);
    lon = ((b + 540) % 360) - 180;
    update();
  };
  const zoomBy = (d) => {
    zoom = clamp(zoom * Math.pow(1.19, d), 0.54, 4.4);
    update();
  };
  el.onpointerdown = (e) => {
    if (e.isPrimary === false || (drag && drag.pointerId !== e.pointerId)) return;
    const control = e.target.closest("button, a");
    if (control && !control.classList.contains("craft")) return;
    e.preventDefault();
    drag = { pointerId: e.pointerId, x: e.clientX, y: e.clientY, lat, lon };
    (control || el).setPointerCapture(e.pointerId);
  };
  el.onpointermove = (e) => {
    if (!drag || drag.pointerId !== e.pointerId) return;
    if (e.buttons === 0) { drag = null; return; }
    setView(drag.lat + ((e.clientY - drag.y) * 64) / r, drag.lon - ((e.clientX - drag.x) * 78) / r);
  };
  el.onpointerup = el.onpointercancel = el.onlostpointercapture = (e) => {
    if (drag?.pointerId === e.pointerId) drag = null;
  };
  el.oncontextmenu = (e) => {
    const control = e.target.closest("button, a");
    if (!control || control.classList.contains("craft")) e.preventDefault();
  };
  el.onwheel = (e) => {
    e.preventDefault();
    zoomBy(-clamp(e.deltaY / 100, -1, 1));
  };
  return {
    paths,
    paint,
    focusPlace(lat, lon) {
      zoom = 4.4;
      setView(lat, lon);
    },
    placeView() {
      if (r) return { project: this.project, zoom: Math.log2(2 * Math.PI * r / 256), key: [lat, lon, x, y, r].join() };
    },
    camera: () => ({ lat, lon, zoom: r ? Math.log2(2 * Math.PI * r / 256) : 2 }),
    setView,
    zoomBy,
    update,
    fit() {
      zoom = 1;
      update();
    },
    destroy() {
      disposed = true;
      resize.disconnect();
      if (draw) canvas.getContext("webgl")?.getExtension("WEBGL_lose_context")?.loseContext();
    },
    reset() {
      zoom = 1;
      setView(...center);
    },
    clouds(enabled) {
      clouds = enabled ? 0.87 : 0;
      update();
    },
    project(lng, a, scale = 1) {
      const t = (lng - lon) * RAD,
        p = a * RAD,
        c = Math.cos(p),
        s = Math.sin(p),
        k = lat * RAD;
      const u = c * Math.sin(t),
        v = Math.cos(k) * s - Math.sin(k) * c * Math.cos(t);
      const z = Math.sin(k) * s + Math.cos(k) * c * Math.cos(t);
      return {
        x: x + r * u * scale,
        y: y - r * v * scale,
        z,
        visible: z >= 0 || (u * u + v * v) * scale * scale > 1,
      };
    },
  };
}
