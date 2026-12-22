// One index per document, shared by every notebook in an exported atlas.
let placeIndex;
function loadPlaces() {
  if (!placeIndex) {
    const data = typeof placeCatalog === "string"
      ? fetch(placeCatalog).then(response => {
          if (!response.ok) throw new Error("Place index unavailable");
          return response.json();
        })
      : Promise.resolve(placeCatalog);
    placeIndex = data.then(createPlaceIndex).catch(error => {
      placeIndex = null;
      throw error;
    });
  }
  return placeIndex;
}

const placeCredit = `City names adapted from <a href="https://www.geonames.org/" target="_blank" rel="noopener">GeoNames</a>
  · <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noopener">CC BY 4.0</a>`;

// The view provides its projection and an anchor for the canvas, immediately
// below the observations. Search and label placement stay independent of data,
// the playback clock, the sidebar and the choice of renderer.
// An Earth view in a notebook places its own camera, so it passes focusInitial: false.
function createGeography({ scene, initial, beforeFocus, focusInitial = true }) {
  const modes = scene.querySelector(".modes");
  const trigger = document.createElement("button");
  trigger.id = "places-toggle";
  trigger.title = "Search places and coordinates";
  trigger.setAttribute("aria-label", "Places");
  trigger.setAttribute("popovertarget", "place-picker");
  trigger.innerHTML = icon("map-pin", 16) + (modes ? "<span>Places</span>" : "");
  if (modes) modes.append(trigger);
  else {
    trigger.className = "icon panel";
    scene.querySelector(".tools").prepend(trigger);
  }

  const archive = archiveTiles?.url && archiveTiles;
  const picker = document.createElement("div");
  picker.id = "place-picker";
  picker.popover = "auto";
  picker.innerHTML = `
    <label class="place-query">${icon("search", 17)}
      <input autofocus autocomplete="off" spellcheck="false" maxlength="128" aria-label="City or latitude, longitude"
        placeholder="City or latitude, longitude" role="combobox" aria-autocomplete="list" aria-controls="place-results" aria-expanded="false">
    </label>
    <div role="status"></div>
    <div id="place-results" role="listbox" aria-label="Matching places" hidden></div>
    <div class="place-selection" hidden>
      <button title="Center on selected place">${icon("map-pin", 16)}<span></span></button>
      <button aria-label="Clear pin" title="Clear pin">${icon("x", 16)}</button>
    </div>
    ${archive ? `<button class="place-archive">${icon("map", 16)}View offline imagery</button>` : ""}
    <label class="place-labels"><input type="checkbox" checked>Show city names</label>
    <small>${placeCredit}</small>`;
  scene.append(picker);
  const input = picker.querySelector("input");
  const status = picker.querySelector("[role=status]");
  const list = picker.querySelector("[role=listbox]");
  const toggle = picker.querySelector("input[type=checkbox]");
  const pin = picker.querySelector(".place-selection");
  const canvas = document.createElement("canvas");
  canvas.className = "geographic-labels";
  canvas.setAttribute("aria-hidden", "true");
  const ctx = canvas.getContext("2d");
  // The combined regional and global credits can wrap to several lines.
  const creditSize = new ResizeObserver(([entry]) => {
    scene.style.setProperty("--map-credit-height", entry.target.offsetHeight + "px");
    lastKey = null;
    draw();
  });
  let index, view, controls, unbind, frame, lastKey, disposed, loading, pending;
  let selected = initial, area, results = [], active = 0;

  function draw() {
    if (!frame && !disposed) frame = requestAnimationFrame(paint);
  }
  function paint() {
    frame = null;
    const state = view?.placeView(canvas);
    if (!state) {
      canvas.hidden = true;
      lastKey = null;
      return;
    }
    if (pending) {
      pending = false;
      focus();
      return;
    }
    if (!index || (state.key && state.key === lastKey)) return;
    lastKey = state.key;
    const origin = scene.getBoundingClientRect();
    const avoid = [];
    for (const box of controls) {
      const r = box.getBoundingClientRect();
      if (r.width && r.height) avoid.push({
        left: r.left - origin.left, right: r.right - origin.left,
        top: r.top - origin.top, bottom: r.bottom - origin.top,
      });
    }
    const width = scene.clientWidth, height = scene.clientHeight;
    const ratio = Math.min(devicePixelRatio, 2);
    const w = Math.round(width * ratio), h = Math.round(height * ratio);
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
      canvas.style.width = width + "px";
      canvas.style.height = height + "px";
    }
    canvas.hidden = false;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    ctx.textBaseline = "middle";
    ctx.lineJoin = "round";
    ctx.font = "600 13px Inter, system-ui, sans-serif";
    const labels = index.labels({
      ...state, width, height, avoid, selected, showLabels: toggle.checked,
      measure: name => ctx.measureText(name).width,
    });
    for (const { x, y, textX, textY, place, selected: pinned } of labels) {
      ctx.fillStyle = pinned ? "#ffdf9e" : "#f8f9fe";
      ctx.strokeStyle = "#070d19dc";
      ctx.lineWidth = pinned ? 4 : 3;
      ctx.beginPath();
      ctx.arc(x, y, pinned ? 5 : 2.5, 0, Math.PI * 2);
      ctx.stroke();
      ctx.fill();
      ctx.strokeText(place.name, textX, textY);
      ctx.fillText(place.name, textX, textY);
    }
  }
  function refresh() {
    lastKey = null;
    pin.hidden = !selected;
    pin.querySelector("span").textContent = selected?.label || "";
    trigger.classList.toggle("pinned", !!selected);
    trigger.title = selected?.label || "Search places and coordinates";
    draw();
  }
  function focus() {
    const { lat, lon } = selected || area;
    // Keep the regional context visible when only the global texture is available.
    let zoom = offlineImagery || !navigator.onLine ? Math.max(5, marbleZoom) : 10;
    if (archive) {
      const [west, south, east, north] = archive.bounds;
      if (lon >= west && lon <= east && lat >= south && lat <= north) {
        const cover = Math.log2(360 * scene.clientWidth / (256 * (east - west)));
        zoom = Math.min(archive.maxZoom, Math.max(archive.minZoom, Math.ceil(cover)));
      }
    }
    view.focusPlace(lat, lon, zoom);
    refresh();
  }
  function choose(place, region) {
    beforeFocus?.();
    selected = place;
    area = region;
    input.value = "";
    search();
    picker.hidePopover();
    focus();
  }
  function clear() {
    selected = area = null;
    pending = false;
    refresh();
  }
  function highlight(i) {
    if (!results.length) return;
    list.children[active]?.setAttribute("aria-selected", "false");
    active = (i + results.length) % results.length;
    const option = list.children[active];
    option.setAttribute("aria-selected", "true");
    input.setAttribute("aria-activedescendant", option.id);
    option.scrollIntoView({ block: "nearest" });
  }
  function search() {
    if (!index) return;
    const query = input.value.trim();
    results = index.search(query);
    list.replaceChildren();
    list.hidden = !results.length;
    input.setAttribute("aria-expanded", String(!list.hidden));
    input.removeAttribute("aria-activedescendant");
    status.textContent = query && !results.length ? "No matches. Try a city or decimal coordinates." : "";
    results.forEach((place, i) => {
      const option = document.createElement("button");
      option.id = "place-result-" + i;
      option.tabIndex = -1;
      option.setAttribute("role", "option");
      option.textContent = place.label;
      option.onclick = () => choose(place);
      list.append(option);
    });
    highlight(0);
  }
  async function load() {
    if (index || loading) return;
    loading = true;
    status.textContent = "Loading cities…";
    try {
      index = await loadPlaces();
      if (disposed) return;
      search();
      refresh();
    } catch {
      status.textContent = "Cities unavailable. Reopen Places to retry.";
    } finally {
      loading = false;
    }
  }
  input.oninput = search;
  input.onkeydown = event => {
    if (event.isComposing || !results.length) return;
    if (event.key === "Enter") choose(results[active]);
    else if (event.key === "ArrowDown") highlight(active + 1);
    else if (event.key === "ArrowUp") highlight(active - 1);
    else return;
    event.preventDefault();
  };
  pin.firstElementChild.onclick = () => choose(selected);
  pin.lastElementChild.onclick = clear;
  toggle.onchange = refresh;
  if (archive) picker.querySelector(".place-archive").onclick = () => {
    const [west, south, east, north] = archive.bounds;
    choose(null, { lat: (south + north) / 2, lon: (west + east) / 2 });
  };
  function position() {
    const rect = trigger.getBoundingClientRect();
    const top = modes ? rect.bottom + 10 : Math.max(8, rect.top - 100);
    picker.style.setProperty("--place-top", Math.min(top, Math.max(8, innerHeight - 258)) + "px");
    picker.style.right = Math.max(8, innerWidth - rect.right - 4) + "px";
  }
  picker.onbeforetoggle = event => {
    if (event.newState === "open") {
      position();
      input.select();
      load();
    }
  };
  window.addEventListener("resize", position);
  load();
  return {
    bind(next) {
      if (next === view) return;
      unbind?.();
      view = next;
      view.paths.before(canvas);
      creditSize.disconnect();
      const credit = view.paths.closest("#tiles, #space")?.querySelector(".tile-credit, .earth-credits");
      if (credit) creditSize.observe(credit);
      else scene.style.removeProperty("--map-credit-height");
      controls = scene.querySelectorAll(
        ".modes,.tools,#open,#settings-toggle,#toggle-time,.storm-location,.volcano-map-controls,.tile-credit,.earth-credits"
      );
      unbind = view.onViewChange?.(draw);
      pending = focusInitial && !!(selected || area);
      refresh();
    },
    draw,
    clear,
    destroy() {
      disposed = true;
      cancelAnimationFrame(frame);
      creditSize.disconnect();
      scene.style.removeProperty("--map-credit-height");
      unbind?.();
      window.removeEventListener("resize", position);
      canvas.remove();
      trigger.remove();
      picker.remove();
    },
  };
}
