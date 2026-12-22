// Shared Web Mercator imagery for Leaflet and Cesium. Keep the 2016 mosaic
// and its CC BY 4.0 attribution together. See tiles.md for provider terms.
const tileCreditLink = (url, text) =>
  `<a href="${url}" target="_blank" rel="noopener noreferrer" style="color:inherit">${text}</a>`;
// A local archive stays offline unless the operator enables public layers.
// Embedded offline figures retain a null URL and only draw the bundled base.
const archiveTiles = typeof regionalImagery !== "undefined" ? regionalImagery : null;
const offlineImagery = !!archiveTiles && !archiveTiles.online;
const marbleMonths = typeof blueMarble === "undefined" ? [] : Object.values(blueMarble ?? {});
// A partial installation still covers the calendar. Search cyclically so
// January can use December, preferring the earlier month on equal distances.
function blueMarbleFor(ms = Date.now()) {
  if (marbleMonths.length < 2) return marbleMonths[0] ?? null;
  const month = new Date(ms).getUTCMonth();
  for (let d = 0; d <= 6; d++) {
    const source = blueMarble[(month - d + 12) % 12 + 1] ?? blueMarble[(month + d) % 12 + 1];
    if (source) return source;
  }
  return null;
}

// The 500 m mosaic resolves roughly zoom 8. A common cutoff keeps detail
// layers stable through month changes, even for mixed-resolution archives.
const marbleZoom = marbleMonths.length && marbleMonths.every(source => source.minZoom <= 5)
  ? Math.min(8, ...marbleMonths.map(source => source.maxZoom)) : 0;
const earthTiles = {
  url: "https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless_3857/default/g/{z}/{y}/{x}.jpg",
  minZoom: Math.max(5, marbleZoom + 1),
  maxZoom: 14,
  credit: `${tileCreditLink("https://maps.eox.at/", "EOxCloudless")}
    ${tileCreditLink("https://cloudless.eox.at/", "https://cloudless.eox.at")} by ${tileCreditLink("https://eox.at/", "EOX IT Services GmbH")}
    (Contains modified Copernicus Sentinel data 2016 &amp; 2017) ·
    ${tileCreditLink("https://creativecommons.org/licenses/by/4.0/", "CC BY 4.0")}`,
};
const earthLayers = [...(offlineImagery ? [] : [earthTiles]), ...(archiveTiles?.url ? [archiveTiles] : [])];
const imageryMaxZoom = Math.max(14, archiveTiles?.maxZoom ?? 0);

// Leaflet owns the tile cache and navigation. Only the observation canvas
// changes on each tick of the satellite replay.
function createTiles(container, { lat, lon, zoom, texture, onSelect, time, onSettled }) {
  const minZoom = () => Math.max(2, Math.ceil(Math.log2(container.clientHeight / 256)));
  const map = L.map(container, {
    zoomControl: false,
    attributionControl: false,
    zoomAnimation: false,
    fadeAnimation: false,
    minZoom: minZoom(),
    maxZoom: imageryMaxZoom,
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
  // Drawn means the base has arrived and no layer on the map still waits for a tile.
  // Count tiles rather than ask isLoading(): Leaflet leaves a layer "loading" when the
  // view leaves its zoom range or bounds before the tiles it asked for arrive.
  const waiting = new Set();
  function watch(grid) {
    if (!onSettled) return;
    grid.on("tileloadstart", ({ tile }) => { waiting.add(tile); settle(); });
    grid.on("tileload tileerror tileunload", ({ tile }) => { waiting.delete(tile); settle(); });
    grid.on("add remove", settle);
  }
  function settle() {
    onSettled(map.hasLayer(layer) && !waiting.size);
  }
  watch(layer);

  // Draw country outlines only at regional scales. Keeping these separate
  // avoids magnifying the coarse boundaries when a high-zoom tile is missing.
  const outlines = L.gridLayer({ maxZoom: 6, zIndex: 5 });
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
  watch(outlines);
  outlines.addTo(map);

  const credit = L.DomUtil.create("div", "tile-credit", container);
  credit.style.cssText = `position:absolute;z-index:660;left:var(--tile-credit-left,12px);
    right:var(--tile-credit-right,12px);bottom:var(--tile-credit-bottom,8px);
    width:fit-content;max-width:calc(100% - var(--tile-credit-left,12px) - var(--tile-credit-right,12px));
    background:#04101fdb;color:#d8e7f4;border-radius:5px;padding:3px 6px;
    font:10px/1.4 Inter,sans-serif;cursor:default`;
  L.DomEvent.disableClickPropagation(credit);
  const localCredit = "NASA Blue Marble · Natural Earth";
  credit.textContent = localCredit;
  function tileLayer(source, zIndex) {
    const [west, south, east, north] = source.bounds || [];
    const detail = L.tileLayer(source.url, {
      minZoom: source.minZoom,
      maxZoom: imageryMaxZoom,
      maxNativeZoom: source.maxZoom,
      bounds: source.bounds ? [[south, west], [north, east]] : undefined,
      zIndex,
      keepBuffer: 1,
      updateWhenIdle: true,
      updateWhenZooming: false,
      referrerPolicy: "no-referrer",
    });
    const loaded = new Set(), retried = new WeakSet();
    detail.on("tileload", ({ tile }) => {
      if (retried.has(tile)) tile.style.display = "";
      loaded.add(tile);
      if (loaded.size === 1) showCredits();
    });
    detail.on("tileerror", ({ tile }) => {
      tile.style.display = "none";
      // Retry a transient public network failure once while still in view.
      // Missing archive tiles are expected at gaps in local coverage.
      if (source !== earthTiles || retried.has(tile)) return;
      retried.add(tile);
      setTimeout(() => {
        if (tile.isConnected && navigator.onLine) tile.src = tile.src;
      }, 750);
    });
    detail.on("tileunload", ({ tile }) => {
      if (loaded.delete(tile) && !loaded.size) showCredits();
    });
    watch(detail);
    return { source, detail, loaded, active: false };
  }
  const details = earthLayers.map((source, index) => tileLayer(source, 3 + index));
  let monthly;
  function setTime(ms) {
    const source = blueMarbleFor(ms);
    if (!source || monthly?.source === source) return;
    monthly?.detail.remove();
    monthly = tileLayer(source, 2);
    monthly.detail.addTo(map);
  }
  function showCredits() {
    const active = details.filter(({ loaded }) => loaded.size);
    if (monthly?.loaded.size) active.unshift(monthly);
    if (active.length) credit.innerHTML = active.map(({ source }) => source.credit).join(" · ");
    else credit.textContent = localCredit;
  }
  function connectivity() {
    for (const item of details) {
      const active = item.source === archiveTiles || navigator.onLine;
      if (active === item.active) continue;
      item.active = active;
      if (active) item.detail.addTo(map);
      else item.detail.remove();
    }
  }
  window.addEventListener("online", connectivity);
  window.addEventListener("offline", connectivity);
  setTime(time);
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
      maxZoom: imageryMaxZoom,
      animate: false,
    });
  }

  return {
    setTime,
    setRegion,
    paths: canvas,
    focusPlace(lat, lon, zoom) {
      map.setView([lat, lon], zoom, { animate: false });
    },
    onViewChange(listener) {
      map.on("move resize", listener);
      return () => map.off("move resize", listener);
    },
    // A pan or zoom has ended, after any inertia.
    onViewSettled(listener) {
      map.on("moveend", listener);
      return () => map.off("moveend", listener);
    },
    placeView(labels) {
      L.DomUtil.setPosition(labels, map.containerPointToLayerPoint([0, 0]));
      const b = map.getBounds();
      return {
        zoom: map.getZoom(),
        bounds: [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()],
        worldWidth: map.getPixelWorldBounds().getSize().x,
        project: (lon, lat) => map.latLngToContainerPoint([lat, lon]),
      };
    },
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
    camera() {
      const { lat, lng } = map.getCenter();
      return { lat, lon: lng - 360 * Math.round(lng / 360), zoom: map.getZoom() };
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
