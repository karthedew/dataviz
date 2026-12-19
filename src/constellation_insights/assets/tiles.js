// Shared Web Mercator imagery for Leaflet and Cesium. Keep the 2016 mosaic
// and its CC BY 4.0 attribution together. See tiles.md for provider terms.
const tileCreditLink = (url, text) =>
  `<a href="${url}" target="_blank" rel="noopener noreferrer" style="color:inherit">${text}</a>`;
const earthTiles = {
  url: "https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless_3857/default/g/{z}/{y}/{x}.jpg",
  minZoom: 5,
  maxZoom: 14,
  credit: `${tileCreditLink("https://maps.eox.at/", "EOxCloudless")}
    ${tileCreditLink("https://cloudless.eox.at/", "https://cloudless.eox.at")} by ${tileCreditLink("https://eox.at/", "EOX IT Services GmbH")}
    (Contains modified Copernicus Sentinel data 2016 &amp; 2017) ·
    ${tileCreditLink("https://creativecommons.org/licenses/by/4.0/", "CC BY 4.0")}`,
};

// Leaflet owns the tile cache and navigation. Only the observation canvas
// changes on each tick of the satellite replay.
function createTiles(container, { lat, lon, zoom, texture, onSelect }) {
  const minZoom = () => Math.max(2, Math.ceil(Math.log2(container.clientHeight / 256)));
  const map = L.map(container, {
    zoomControl: false,
    attributionControl: false,
    zoomAnimation: false,
    fadeAnimation: false,
    minZoom: minZoom(),
    maxZoom: earthTiles.maxZoom,
    maxBounds: [
      [-85.05113, -Infinity],
      [85.05113, Infinity],
    ],
    maxBoundsViscosity: 1,
  }).setView([lat, lon], zoom);
  container.style.background = "#08172c";

  // Build the land boundary path once in zoom-0 pixel coordinates.
  const boundaries = new Path2D();
  if (typeof borders !== "undefined") {
    for (const segment of borders) {
      segment.forEach(([lng, lat], i) => {
        const { x, y } = map.project([lat, lng], 0);
        if (i) boundaries.lineTo(x, y);
        else boundaries.moveTo(x, y);
      });
    }
  }

  const image = new Image();
  // Keep a local base under every request. At zoom 4 the 4096px texture
  // already spans its native width, so reuse those tiles for deeper views.
  const layer = L.gridLayer({ maxNativeZoom: 4, zIndex: 1 });
  layer.createTile = ({ x, y, z }) => {
    const tile = document.createElement("canvas");
    const size = (tile.width = tile.height = 256);
    const ctx = tile.getContext("2d");
    const n = 2 ** z;
    const width = image.naturalWidth / n;
    // Inverse Web Mercator y to equirectangular source row.
    const row = (i) => {
      const v = (y + i / size) / n;
      const latitude = Math.atan(Math.sinh(Math.PI * (1 - 2 * v)));
      return image.naturalHeight * (0.5 - latitude / Math.PI);
    };
    let top = row(0);
    for (let i = 0; i < size; i++) {
      const bottom = row(i + 1);
      ctx.drawImage(image, x * width, top, width, bottom - top, 0, i, size, 1);
      top = bottom;
    }
    ctx.fillStyle = "rgba(5, 20, 43, 0.43)";
    ctx.fillRect(0, 0, size, size);
    return tile;
  };
  image.onload = () => layer.addTo(map);
  image.src = texture;

  // Draw country outlines only at regional scales. Keeping these separate
  // avoids magnifying the coarse boundaries when a high-zoom tile is missing.
  const outlines = L.gridLayer({ maxZoom: 6, zIndex: 3 });
  outlines.createTile = ({ x, y, z }) => {
    const tile = document.createElement("canvas");
    const size = (tile.width = tile.height = 256);
    const ctx = tile.getContext("2d");
    const n = 2 ** z;
    ctx.translate(-x * size, -y * size);
    ctx.scale(n, n);
    ctx.strokeStyle = "rgba(206, 226, 246, 0.46)";
    ctx.lineWidth = 0.85 / n;
    ctx.stroke(boundaries);
    return tile;
  };
  outlines.addTo(map);

  const detail = L.tileLayer(earthTiles.url, {
    minZoom: earthTiles.minZoom,
    maxZoom: earthTiles.maxZoom,
    zIndex: 2,
    keepBuffer: 1,
    updateWhenIdle: true,
    updateWhenZooming: false,
    referrerPolicy: "no-referrer",
  });
  const credit = L.DomUtil.create("div", "tile-credit", container);
  credit.style.cssText = `position:absolute;z-index:660;left:var(--tile-credit-left,12px);
    right:var(--tile-credit-right,12px);bottom:var(--tile-credit-bottom,8px);
    width:fit-content;max-width:calc(100% - var(--tile-credit-left,12px) - var(--tile-credit-right,12px));
    background:#04101fdb;color:#d8e7f4;border-radius:5px;padding:3px 6px;
    font:10px/1.4 Inter,sans-serif;cursor:default`;
  L.DomEvent.disableClickPropagation(credit);
  const localCredit = "NASA Blue Marble · Natural Earth";
  credit.textContent = localCredit;
  const loaded = new Set();
  detail.on("tileload", ({ tile }) => {
    loaded.add(tile);
    if (loaded.size === 1) credit.innerHTML = earthTiles.credit;
  });
  detail.on("tileerror", ({ tile }) => {
    tile.style.display = "none";
  });
  detail.on("tileunload", ({ tile }) => {
    if (loaded.delete(tile) && !loaded.size) credit.textContent = localCredit;
  });
  function connectivity() {
    if (navigator.onLine) detail.addTo(map);
    else detail.remove();
  }
  window.addEventListener("online", connectivity);
  window.addEventListener("offline", connectivity);
  connectivity();

  const canvas = L.DomUtil.create("canvas", "observations", map.getPane("overlayPane"));
  canvas.style.pointerEvents = "none";
  const ctx = canvas.getContext("2d");
  const sprites = new Map();
  function marker(color) {
    if (!sprites.has(color)) {
      const sprite = document.createElement("canvas");
      sprite.width = sprite.height = 64;
      const pen = sprite.getContext("2d");
      const glow = pen.createRadialGradient(32, 32, 0, 32, 32, 32);
      glow.addColorStop(0, color);
      glow.addColorStop(1, "transparent");
      pen.fillStyle = glow;
      pen.globalAlpha = 0.48;
      pen.fillRect(0, 0, 64, 64);
      pen.globalAlpha = 1;
      pen.beginPath();
      pen.arc(32, 32, 10, 0, Math.PI * 2);
      pen.fillStyle = color;
      pen.fill();
      pen.lineWidth = 2;
      pen.strokeStyle = "rgba(255,255,255,.86)";
      pen.stroke();
      sprites.set(color, sprite);
    }
    return sprites.get(color);
  }

  let points = [],
    lines = [],
    hits = [];
  function paint() {
    const { x: w, y: h } = map.getSize();
    const ratio = Math.min(devicePixelRatio, 2);
    if (canvas.width !== Math.round(w * ratio) || canvas.height !== Math.round(h * ratio)) {
      canvas.width = Math.round(w * ratio);
      canvas.height = Math.round(h * ratio);
      canvas.style.width = w + "px";
      canvas.style.height = h + "px";
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    }
    L.DomUtil.setPosition(canvas, map.containerPointToLayerPoint([0, 0]));
    ctx.clearRect(0, 0, w, h);
    const world = map.getPixelWorldBounds().getSize().x;
    for (const { color, coords } of lines) {
      // Unwrap each segment relative to the last sample. A dateline crossing
      // then follows the short path in every visible copy of the world.
      const path = new Path2D();
      let previous,
        left = Infinity,
        right = -Infinity;
      for (const coord of coords) {
        let { x, y } = map.latLngToContainerPoint(coord);
        if (previous === undefined) path.moveTo(x, y);
        else {
          x += world * Math.round((previous - x) / world);
          path.lineTo(x, y);
        }
        left = Math.min(left, x);
        right = Math.max(right, x);
        previous = x;
      }
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.5;
      for (let i = Math.ceil(-right / world); i <= (w - left) / world; i++) {
        ctx.save();
        ctx.translate(i * world, 0);
        ctx.stroke(path);
        ctx.restore();
      }
    }

    hits = [];
    for (const point of points) {
      const { x, y } = map.latLngToContainerPoint([point.lat, point.lon]);
      const r = point.radius * 3.2;
      if (y < -r || y > h + r) continue;
      for (let px = x - world * Math.floor((x + r) / world); px <= w + r; px += world) {
        if (point.symbol) drawObservation(ctx, point, px, y);
        else ctx.drawImage(marker(point.color), px - r, y - r, 2 * r, 2 * r);
        hits.push({ point, x: px, y });
      }
    }
  }

  const tip = L.DomUtil.create("div", "map-tip", container);
  tip.style.cssText = `position:absolute;pointer-events:none;z-index:670;padding:7px 10px;
    background:#061426f5;border:1px solid #bcdcf044;border-radius:7px;color:#effaff;
    box-shadow:0 2px 12px #0006;max-width:min(280px,80%);font-size:12px;line-height:1.5;
    overflow-wrap:anywhere;white-space:pre-line`;
  function hide() {
    tip.hidden = true;
    container.style.cursor = "";
  }
  hide();
  map.on("mousemove click", ({ containerPoint, type }) => {
    let best = Infinity,
      match;
    for (const { point, x, y } of hits) {
      const distance = (containerPoint.x - x) ** 2 + (containerPoint.y - y) ** 2;
      if (distance <= Math.max(8, point.radius) ** 2 && distance <= best) {
        best = distance;
        match = point;
      }
    }
    if (!match) return hide();
    if (type === "click") return onSelect?.(match.id);
    container.style.cursor = "pointer";
    tip.textContent = match.label;
    tip.hidden = false;
    tip.style.left =
      Math.max(0, Math.min(containerPoint.x + 12, container.clientWidth - tip.offsetWidth - 8)) + "px";
    tip.style.top = Math.max(0, containerPoint.y - tip.offsetHeight - 8) + "px";
  });
  map.on("move resize", paint).on("mouseout movestart", hide);
  const observer = new ResizeObserver(() => {
    map.invalidateSize({ animate: false });
    map.setMinZoom(minZoom());
  });
  observer.observe(container);

  // A fixed reference stays registered to the tiles while the time-filtered
  // observations are redrawn. Neither the label nor the ring absorbs clicks.
  let boundary, reference;
  function setRegion(lat, lon, km, title) {
    boundary?.remove();
    reference?.remove();
    boundary = L.circle([lat, lon], {
      radius: km * 1000,
      fill: false,
      color: "#fff4de",
      weight: 1.2,
      opacity: 0.68,
      dashArray: "5 5",
      interactive: false,
    }).addTo(map);
    const tag = document.createElement("span");
    tag.textContent = title;
    reference = L.marker([lat, lon], {
      icon: L.divIcon({ className: "region-pin", html: tag, iconSize: [0, 0] }),
      keyboard: false,
      interactive: false,
    }).addTo(map);
    map.fitBounds(boundary.getBounds(), {
      paddingTopLeft: [15, 28],
      paddingBottomRight: [50, 43],
      maxZoom: earthTiles.maxZoom,
      animate: false,
    });
  }

  return {
    setRegion,
    zoomBy(delta) {
      map.setZoom(map.getZoom() + delta);
    },
    reset() {
      map.setView([lat, lon], zoom);
    },
    setView(lat, lon, level = map.getZoom()) {
      map.setView([lat, lon], level);
    },
    fitBounds(bounds, options) {
      map.fitBounds(bounds, options);
    },
    getZoom() {
      return map.getZoom();
    },
    getCenter() {
      return map.getCenter();
    },
    draw(nextPoints, nextLines = []) {
      points = nextPoints;
      lines = nextLines;
      paint();
    },
    destroy() {
      image.onload = null;
      observer.disconnect();
      window.removeEventListener("online", connectivity);
      window.removeEventListener("offline", connectivity);
      credit.remove();
      hide();
      tip.remove();
      map.remove();
    },
  };
}
