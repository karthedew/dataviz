// Mapzen Terrarium encodes metres as RGB digits. Decode before filtering so
// interpolating across a carry in one of the channels can't create ridges.
const terrainSource = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium";
const terrainCredit = '<a href="https://github.com/tilezen/joerd/blob/master/docs/attribution.md" target="_blank" rel="noopener noreferrer">Mapzen terrain & contributors</a>';
// The summit catalog supplies the position for volcano links. These optional
// camera settings also define the Earth view's quick destinations.
const terrainViews = {
  "mount-rainier": { name: "Mount Rainier", lat: 46.853, lon: -121.76, km: 16, tilt: 73, heading: 0 },
  "mount-st-helens": { name: "Mount St. Helens", lat: 46.2, lon: -122.18, km: 7, tilt: 65, heading: 180 },
  kilauea: { name: "Kīlauea", lat: 19.421, lon: -155.287, km: 6, tilt: 60, heading: 325 },
  fuji: { name: "Mount Fuji", lat: 35.361, lon: 138.727, km: 15, tilt: 73, heading: 20 },
  everest: { name: "Mount Everest", lat: 27.988, lon: 86.925, km: 14, tilt: 73, heading: 30 },
};

function terrariumHeights(pixels) {
  const heights = new Float32Array(pixels.length / 4);
  for (let i = 0; i < heights.length; i++) {
    const j = i * 4;
    // Keep the sea surface at zero rather than exposing the ocean floor.
    heights[i] = Math.max(0, pixels[j] * 256 + pixels[j + 1] + pixels[j + 2] / 256 - 32768);
  }
  return heights;
}

async function loadTerrainTile(key, signal) {
  const response = await fetch(terrainSource + "/" + key + ".png", { signal });
  if (!response.ok) throw new Error("Elevation unavailable for " + key);
  const image = await createImageBitmap(await response.blob(), { colorSpaceConversion: "none" });
  try {
    if (image.width !== 256 || image.height !== 256) throw new Error("Unexpected elevation tile size");
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 256;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(image, 0, 0);
    return terrariumHeights(ctx.getImageData(0, 0, 256, 256).data);
  } finally {
    image.close();
  }
}

// Cesium uses geographic tiles across the entire globe, including the polar
// caps. Reproject Web Mercator samples at shared mesh vertices. At level L
// there are 2^(L+1) geographic tiles across, 32 intervals each, so the
// matching 256-pixel DEM zoom is L-2. Boundaries use both adjacent rasters.
function terrainGrid(x, y, level) {
  const z = Math.min(level - 2, 14);
  const size = 256 * 2 ** z;
  const step = size / (32 * 2 ** (level + 1));
  const columns = [], rows = [];
  for (let i = 0; i <= 32; i++) {
    columns.push((x * 32 + i) * step - 0.5);
    const lat = Math.PI / 2 - (y * 32 + i) * step * 2 * Math.PI / size;
    const v = (1 - Math.asinh(Math.tan(lat)) / Math.PI) * 0.5;
    rows.push(v < 0 || v > 1 ? null : clamp(v * size - 0.5, 0, size - 1));
  }
  return { z, size, columns, rows };
}

function createEarthTerrain(C, load = loadTerrainTile) {
  const cache = new Map();
  const controller = new AbortController();
  let active = 0;
  function raster(key) {
    let entry = cache.get(key);
    if (entry) cache.delete(key);
    else {
      // Returning undefined from the Cesium callback defers the request to
      // a later frame. Panning doesn't build up a queue for abandoned views.
      if (active >= 8) return;
      active++;
      entry = load(key, controller.signal).catch(() => null).finally(() => { active--; });
    }
    cache.set(key, entry);
    if (cache.size > 96) cache.delete(cache.keys().next().value);
    return entry;
  }
  function callback(x, y, level) {
    const heights = new Float32Array(33 * 33);
    if (level < 6) return heights;
    const { z, size, columns, rows } = terrainGrid(x, y, level);
    const wrap = (u) => (u + size) % size;
    const west = Math.floor(columns[0]);
    const east = Math.floor(columns[32]) + 1;
    const valid = rows.filter((v) => v !== null);
    if (!valid.length) return heights;
    const north = Math.floor(valid[0]);
    const south = Math.min(size - 1, Math.floor(valid.at(-1)) + 1);
    const rasters = new Map(), pending = [];
    const stride = 2 ** z;
    for (let ty = north >> 8; ty <= south >> 8; ty++) {
      for (let col = west >> 8; col <= east >> 8; col++) {
        const tx = (col + stride) % stride;
        const tile = raster([z, tx, ty].join("/"));
        if (!tile) return;
        pending.push(tile);
        rasters.set(ty * stride + tx, pending.length - 1);
      }
    }
    return Promise.all(pending).then((tiles) => {
      if (tiles.includes(null)) throw new Error("Elevation unavailable, using coarser terrain");
      function pixel(u, v) {
        const tile = tiles[rasters.get((v >> 8) * stride + (u >> 8))];
        return tile[(v & 255) * 256 + (u & 255)];
      }
      for (let row = 0; row <= 32; row++) {
        const v = rows[row];
        if (v === null) continue;
        const top = Math.floor(v), bottom = Math.min(size - 1, top + 1);
        for (let col = 0; col <= 32; col++) {
          const u = columns[col], frac = u - Math.floor(u);
          const a = wrap(Math.floor(u)), b = wrap(Math.floor(u) + 1);
          const lo = (1 - frac) * pixel(a, top) + frac * pixel(b, top);
          const hi = (1 - frac) * pixel(a, bottom) + frac * pixel(b, bottom);
          heights[row * 33 + col] = lo + (v - top) * (hi - lo);
        }
      }
      return heights;
    });
  }
  const provider = new C.CustomHeightmapTerrainProvider({ width: 33, height: 33, callback });
  // Cesium upsamples the parent mesh when an elevation request fails.
  provider.errorEvent.addEventListener((error) => { error.retry = false; });
  return {
    provider,
    destroy() {
      controller.abort();
      cache.clear();
    },
  };
}

// Only Earth views instantiate these controls. Keeping them outside the
// canvas makes all the gestures available by keyboard and on touchscreens.
function createTerrainControls() {
  const button = $("#terrain");
  const panel = document.createElement("section");
  panel.id = "terrain-controls";
  panel.className = "panel";
  panel.setAttribute("popover", "auto");
  panel.setAttribute("aria-label", "Terrain view");
  panel.innerHTML = `
    <div class="panel-heading"><h2>${icon("mountain")}Terrain</h2>${btn("close-terrain", "Close terrain", "x")}</div>
    <div class="terrain-body">
      <div class="tabs">
        <button id="overhead">Overhead</button>
        <button id="oblique">Oblique</button>
      </div>
      <label>Tilt <output id="tilt-angle"></output>
        <input type="range" id="tilt" aria-label="Tilt" min="0" max="75" step="1"></label>
      <label>Bearing <output id="bearing-angle"></output>
        <input type="range" id="bearing" aria-label="Bearing" min="0" max="359" step="1"></label>
      <select id="terrain-place" aria-label="Explore terrain">
        <option value="">Explore a peak…</option>
        ${Object.entries(terrainViews).map(([id, site]) => `<option value="${id}">${esc(site.name)}</option>`).join("")}
      </select>
      <small id="terrain-elevation"></small>
      <small class="terrain-hint">Shift + drag to tilt and rotate</small>
    </div>`;
  $("#scene").append(panel);
  button.setAttribute("popovertarget", panel.id);
  $("#close-terrain").onclick = () => panel.hidePopover();
  const tilt = $("#tilt"), heading = $("#bearing");
  const place = $("#terrain-place");
  let view;
  panel.onbeforetoggle = (event) => {
    if (event.newState !== "open") return;
    const rect = button.getBoundingClientRect();
    panel.style.right = Math.max(8, window.innerWidth - rect.left + 10) + "px";
    const offset = window.innerWidth <= 800 ? 326 : 130;
    panel.style.top = clamp(rect.top - offset, 8, Math.max(8, window.innerHeight - 348)) + "px";
  };
  tilt.oninput = heading.oninput = () => view.orient(+tilt.value, +heading.value);
  $("#overhead").onclick = () => view.orient(0, 0);
  $("#oblique").onclick = () => view.orient(68, +heading.value);
  place.onchange = () => {
    if (!place.value) return;
    const { lat, lon, km, tilt, heading } = terrainViews[place.value];
    view.setView(lat, lon, km, tilt, heading);
    place.value = "";
    panel.hidePopover();
  };
  let previous;
  return {
    bind(globe, visible) {
      view = globe;
      button.hidden = !visible || !view?.orient;
      if (button.hidden && panel.matches(":popover-open")) panel.hidePopover();
    },
    update({ tilt: angle, heading: bearing, close, elevation }) {
      const level = close && elevation > 1 ? Math.round(elevation) : 0;
      const available = !offlineImagery && navigator.onLine;
      const state = [Math.round(angle), Math.round(bearing) % 360, level, available];
      const key = state.join("/");
      if (key === previous) return;
      previous = key;
      tilt.value = state[0];
      heading.value = state[1];
      for (const control of [tilt, heading]) {
        control.style.setProperty("--progress", 100 * control.value / control.max + "%");
        control.setAttribute("aria-valuetext", control.value + " degrees");
      }
      $("#tilt-angle").textContent = tilt.value + "°";
      $("#bearing-angle").textContent = heading.value + "°";
      $("#overhead").classList.toggle("active", !angle);
      $("#oblique").classList.toggle("active", !!angle);
      button.classList.toggle("lit", !!angle || !!bearing);
      const status = $("#terrain-elevation");
      status.hidden = available && !level;
      status.textContent = available
        ? "Center elevation ≈ " + level.toLocaleString() + " m"
        : "Offline · elevation tiles unavailable";
    },
  };
}
