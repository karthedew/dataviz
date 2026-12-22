const $ = (selector) => document.querySelector(selector);
const root = $("#atlas");
if (textures.stars) root.style.setProperty("--star-map", `url("${textures.stars}")`);
const esc = (s) =>
  String(s)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
const icon = (id, size = 18) =>
  `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${
    icons[id] || icons.globe
  }</svg>`;
const btn = (key, label, glyph, cls = "") =>
  `<button type="button" class="icon ${cls}" id="${key}" aria-label="${label}" title="${label}">${icon(
    glyph,
  )}</button>`;
const number = new Intl.NumberFormat("en-US", { maximumFractionDigits: 3 }).format;
const dayLabel = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  timeZone: "UTC",
}).format;
function dateLabel(ms, mode) {
  const d = new Date(ms);
  if (mode === "date") return dayLabel(d);
  const time = d.toISOString().slice(11, 16);
  return mode === "time" ? time : dayLabel(d) + " · " + time;
}
// Keep notebook links native so opening another tab, copying a URL and the
// hash-based offline export all work the same way.
function bindNotebookPicker(nav) {
  const toggle = nav.querySelector("button");
  const panel = nav.querySelector("#notebook-picker");
  const search = panel.querySelector("input");
  const status = panel.querySelector("[role=status]");
  const links = [...panel.querySelectorAll("a")];
  nav.querySelector(".active")?.setAttribute("aria-current", "page");

  const categories = panel.querySelector("#categories");
  let category = "";
  function filter() {
    const terms = search.value.trim().toLowerCase().split(/\s+/);
    let count = 0;
    for (const link of links) {
      const name = (link.textContent + " " + (link.dataset?.terms || "")).toLowerCase();
      link.hidden = (!!category && link.dataset.category !== category) || !terms.every((word) => name.includes(word));
      if (!link.hidden) count++;
    }
    status.textContent = count ? "" : "No matching notebooks";
  }
  function chooseCategory(value) {
    category = value;
    for (const button of categories?.querySelectorAll("button") || [])
      button.setAttribute("aria-pressed", String(button.dataset.category === category));
    filter();
    panel.querySelector("#notebook-results").scrollTop = 0;
  }
  if (categories) categories.onclick = (event) => {
    const b = event.target.closest("button");
    if (b) chooseCategory(b.dataset.category);
  };
  function closeOutside(event) {
    if (!toggle.contains(event.target) && !panel.contains(event.target)) close();
  }
  function close() {
    panel.hidden = true;
    toggle.setAttribute("aria-expanded", "false");
    document.removeEventListener("pointerdown", closeOutside, true);
    document.removeEventListener("focusin", closeOutside);
  }
  function open() {
    search.value = "";
    chooseCategory("");
    panel.hidden = false;
    toggle.setAttribute("aria-expanded", "true");
    document.addEventListener("pointerdown", closeOutside, true);
    document.addEventListener("focusin", closeOutside);
    // Don't cover the list with a touch keyboard until the user taps search.
    if (matchMedia("(pointer: fine)").matches) search.focus();
  }
  search.oninput = filter;
  toggle.onclick = () => panel.hidden ? open() : close();
  panel.onclick = (event) => {
    if (event.target.closest("a")) close();
  };
  nav.onkeydown = (event) => {
    if (event.isComposing) return;
    if (event.key === "ArrowDown" && panel.hidden && event.target === toggle) {
      event.preventDefault();
      open();
      search.focus();
      return;
    }
    if (panel.hidden) return;
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      close();
      toggle.focus();
    } else if (event.key === "Enter" && event.target === search) {
      event.preventDefault();
      links.find((link) => !link.hidden)?.click();
    } else if (["ArrowDown", "ArrowUp"].includes(event.key)) {
      event.preventDefault();
      const options = [search, ...links.filter((link) => !link.hidden)];
      const index = options.indexOf(event.target);
      const next = event.key === "ArrowDown" ? index + 1 : index - 1;
      options[(next + options.length) % options.length].focus();
    }
  };
  return close;
}
function mountAtlas(model, earthView) {
  // A page that opens on a notebook has the toolbar and builds no Earth view.
  let suspended = !!model.application?.active?.();
  // A notebook's own Earth view: no toolbar, Bodies or details dialog.
  const embed = !!model.embed;
  if (model.kind === "soh") return mountSoh(model);
  let unbindHeader, unbindClear, sidebar, geography;
  let wide, refreshChart, highlight, disposePlayer, daylight, daylightTimer, terrain;
  let query = new URLSearchParams(pages ? location.hash.split("?")[1] : location.search);
  if (query.get("view") === "presentation") {
    query.set("view", "briefing");
    history.replaceState(history.state, "", (pages ? `#${model.kind}?` : "?") + query);
  }
  const defaultView = model.defaultView === "presentation" ? "briefing" : model.defaultView;
  if (!query.has("view") && ["briefing", "bulletin"].includes(defaultView)) query.set("view", defaultView);
  const lightning = model.kind === "lightning";
  if (lightning) {
    const canonical = lightningQuery(query, model.defaultView);
    if (canonical.toString() !== query.toString())
      history.replaceState(history.state, "", (pages ? "#lightning?" : "?") + canonical);
    query = canonical;
  }
  // Older spacecraft links and bookmarks requested the former standalone view.
  if (model.kind === "space_weather" && query.get("view") === "flares") {
    query.set("view", "observations");
    history.replaceState(history.state, "", (pages ? "#space_weather?" : "?") + query);
  }
  const view = query.get("view") ?? defaultView;
  const report = !!model.studies && model.kind !== "overview" && ["briefing", "bulletin"].includes(view);
  const lightningEvents = lightning && !report && query.get("tab") === "events";
  const story = !!model.story && view === "story";
  const solarNotebook = model.kind === "space_weather";
  const disk = solarNotebook && !!model.solarEvents && !story && !report;
  let storyGroup;
  const storm =
    !report &&
    !story &&
    !!model.storms &&
    (lightningEvents || model.kind === "storm" || view === "storm" || (!lightning && !view && query.has("storm")));
  const {
    kind,
    orbits,
    studies,
    ground = [],
    rows = [],
    source,
    body,
    center = [22, -92],
    color = "#e2c28d",
  } = model;
  const volcano = kind === "volcanology",
    solar = body === "sun",
    system = kind === "sun_earth" && typeof createSolarSystem === "function",
    lighting = !volcano && !storm && (!solar || system) && typeof createDaylight === "function",
    overview = kind === "overview",
    study = !!studies && !overview;
  const sats = orbits?.segments ? orbits.satellites.map(s => ({...s})) : orbits?.satellites || [],
    // The application can select a satellite that has no published track.
    untracked = model.untracked || [],
    fleet = model.bodies ? model.bodies.map((id) => [...sats, ...untracked].find((s) => s.id === id)) : sats,
    groups = [...new Set(fleet.map((s) => s.group))];
  const apogees = new Map(sats.map((s) => [s, s.positions.reduce((a, p) => Math.max(a, p[2]), 0)]));
  const maxAltitude = Math.max(35786, ...apogees.values());
  const palette = [
    "#54deff",
    "#b995ff",
    "#ffbd64",
    "#5be6ae",
    "#ff829e",
    "#689cff",
    "#f3e363",
    "#ff9372",
  ];
  const tones = new Map(fleet.map((s) => [s.group, s.color]));
  const groupColor = (key) => tones.get(key) || palette[groups.indexOf(key) % palette.length];
  const replay = model.replay && createReplay(model.replay);
  const timed = !!(replay || orbits);
  const bodies = !!(replay && (fleet.length || ground.length));
  let now = !timed,
    reading,
    sceneMode = "pair";
  const start = model.replay?.start ?? Date.parse(orbits?.start);
  const step = (orbits?.step_seconds ?? 60) * 1000;
  const end = replay ? (model.replay.end - start) / step : sats[0]?.positions.length - 1;
  const min = Math.min(...rows.map((r) => r.value)),
    max = Math.max(...rows.map((r) => r.value));
  const trackAt = sats.length && replay ? orbitClock(orbits, sats, step) : null;
  // Open historic selections near the end of actual coverage, even if the
  // requested range is shorter than the usual 14-hour replay lead-in.
  const last = replay && model.period?.coverage.at(-1);
  let cursor = embed && Number.isFinite(model.time) ? clamp((model.time - start) / step, 0, end)
    : last ? (last.end - start - Math.min(60000, (last.end - last.start) / 2)) / step
    : Math.max(0, end - (14 * 3600000) / step),
    frame = trackAt ? trackAt(start + cursor * step) : cursor,
    playing = false,
    speed = embed && Number.isFinite(model.replay?.speed) ? model.replay.speed / 600 : replay ? 5 : 1,
    overviewSpeed,
    lastTick,
    animation,
    showPaths = true,
    trueScale = false,
    clouds = true;
  try {
    clouds = localStorage.getItem("orbital.clouds") !== "off";
  } catch {
    /* Sandboxed notebook */
  }
  let globe,
    map,
    groundTrack,
    orbitFocus,
    flat = kind === "tiles" || model.view === "tiles",
    tab = fleet.length ? "satellites" : "ground",
    bodySearch = "",
    expanded,
    selected,
    filter = query.has("min") && Number.isFinite(+query.get("min"))
      ? clamp(+query.get("min"), min, max) : min;
  const hidden = new Set(),
    enabledGround = new Set();
  const visibleSatellite = (s) => frame !== null && !hidden.has(s.group) && (!orbitFocus || orbitFocus === s);
  const link = (slug, text, cls = "", search = "") => {
    if (model.application) return model.application.link(slug, text, cls);
    const target = pages ? "#" + (slug || "overview") : "/" + (slug ? slug + "/" : "");
    const params = new URLSearchParams(search.replaceAll("&amp;", "&"));
    if (!pages) {
      if (query.has("poll")) params.set("poll", query.get("poll"));
      if (model.period) {
        params.set("from", new Date(model.period.start).toISOString());
        params.set("to", new Date(model.period.end).toISOString());
      } else if (query.has("snapshot")) params.set("snapshot", model.snapshot);
    }
    return `<a class="${cls}" href="${target}${params.size ? "?" + esc(params) : ""}">${text}</a>`;
  };
  const compareLayers = (time, label) =>
    link("", icon("layers", 16) + label + icon("arrow-right", 15), "study-link", "?t=" + time);
  function eventMetadata(row) {
    if (!Number.isFinite(row.depth_km)) return "";
    const url = row.url && row.url.startsWith("https://earthquake.usgs.gov/") ? row.url : null;
    return (
      `<p>Depth ${number(row.depth_km)} km</p>` +
      (url
        ? `<a class="study-link" href="${esc(
            url,
          )}" target="_blank" rel="noopener noreferrer">USGS event ${icon(
            "arrow-up-right",
            14,
          )}</a>`
        : "")
    );
  }
  function nearbyReplay(row) {
    let nearest,
      distance = 50;
    for (const site of model.summits || []) {
      const phi = row.lat * RAD,
        other = site.lat * RAD;
      const h =
        Math.sin((phi - other) / 2) ** 2 +
        Math.cos(phi) * Math.cos(other) * Math.sin(((row.lon - site.lon) * RAD) / 2) ** 2;
      const km = 12742.0176 * Math.asin(Math.sqrt(h));
      if (km <= distance) {
        nearest = site;
        distance = km;
      }
    }
    if (!nearest) return "";
    return link(
      "volcanology",
      icon("mountain", 16) + esc(nearest.name) + " replay" + icon("arrow-right", 15),
      "study-link",
      "?volcano=" +
        encodeURIComponent(nearest.id) +
        "&amp;t=" +
        row.time +
        "&amp;radius=" +
        (distance > 25 ? 50 : 25),
    );
  }
  // Keep the scientific context available on both the map and replay views.
  const plots = !study || story || report ? "" : solarNotebook
    ? solarPlots(model.solarEvents, model.solarWind)
    : !solar ? studyPlots(model, { storm }) : "";
  function header() {
    return insightsHeader(model, { link, plots, bodies, camera: !report && !volcano && !storm && !solarNotebook, view });
  }
  function showDialog(title, html) {
    const d = $("dialog");
    d.setAttribute("aria-label", title);
    d.innerHTML = `<div class="dialog-title"><h2>${esc(title)}</h2>${btn(
      "close",
      "Close",
      "x",
    )}</div>${html}`;
    $("#close").onclick = () => d.close();
    d.showModal();
    d.onclick = (e) => {
      if (e.target === d && e.clientX < d.getBoundingClientRect().left) d.close();
    };
  }
  function about() {
    if (disk) {
      const data = model.solarEvents;
      showDialog("Solar events and forecast", `<p>${esc(data.description)}</p>
        <p>The disk shows locations at different event times. Region centers approximate flare positions only where a specific region was reported. Select a marker for its source and the observation time of the sunspot group.</p>
        <p>Event window · ${dateLabel(data.start)} to ${dateLabel(data.end)} UTC. Forecasts have their own issue times and validity dates.</p>
        ${data.sources.map((s) => `<p><a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${esc(s.name)} ${icon("arrow-up-right", 14)}</a></p>`).join("")}
        <small>Icechunk snapshot · ${esc(model.snapshot)}</small>`);
      return;
    }
    const cov = model.coverage;
    const table = cov
      ? `<h3>Samples by UTC day</h3><div class="scroll"><table><thead><tr><th>Notebook</th>${cov.days
          .map((d) => `<th>${dateLabel(d, "date")}</th>`)
          .join("")}</tr></thead>
        <tbody>${Object.entries(cov.counts)
          .map(
            ([k, n]) =>
              `<tr><td>${link(k, studies[k].title)}</td>${n
                .map((v) => `<td>${v === null ? "—" : number(v)}</td>`)
                .join("")}</tr>`,
          )
          .join("")}</tbody></table></div>
        <p>Counts describe the saved samples. A dash means no coverage. Sampling intervals differ across notebooks.</p>`
      : "";
    const refs = [
      ...(orbits ? [{ ...orbits, name: "CelesTrak" }] : []),
      ...(replay?.layers || []).map((l) => ({
        ...l.source,
        name: l.title + " · " + l.source.agency,
      })),
      ...ground,
      ...(model.volcanology?.sources || []),
      ...(storm ? [activeStormProduct()?.storms.source ?? model.storms.source] : source ? [source] : []),
    ];
    showDialog(
      "About the data",
      `
       ${
         storm
           ? '<p>Each dot appears at the first recorded event of a GOES flash. Choose a tail to keep it visible for that many minutes. The regions are fixed geographic windows and can cover multiple storm cells. <a href="https://www.nssl.noaa.gov/education/svrwx101/lightning/detection/" target="_blank" rel="noopener">NOAA GLM</a> observes total lightning and cannot tell whether a flash reached the ground. The weekly sample is a separate, sparse dataset.</p>'
           : ""
       }
       ${
         story
           ? "<p>Each chapter uses the notebook’s selection. Selecting a bar shows its records on the map and highlights them in the comparison plot. Faint points preserve the rest of the sample for context. The outlined point marks the peak or your chosen reading. Earth’s lighting follows that time until you choose Now.</p>"
           : ""
       }
       ${
         kind === "earthquake" && Number.isFinite(rows[0]?.depth_km)
           ? '<p>Depth is measured in kilometers, positive downward. Shallow events can have negative estimates. See the <a href="https://www.usgs.gov/faqs/what-does-it-mean-earthquake-occurred-a-depth-0-km-how-can-earthquake-have-a-negative-depth" target="_blank" rel="noopener noreferrer">USGS explanation of depth reference levels</a>.</p>'
           : ""
       }
       ${
         volcano
           ? "<p>The map shows thermal pixels and earthquake epicenters within the chosen distance of the summit. These are nearby observations. Proximity alone cannot establish volcanic origin. An empty window may reflect a gap in satellite coverage.</p><p>Each timeline row spans the saved week. Orange bars show the highest per-pixel radiative power per hour. Green bars count earthquakes by hour. Gold marks show USGS publication times. The report panel holds the latest notice issued by the cursor time, including regional updates. These archived notices cannot establish current hazards.</p>"
           : ""
       }
       ${
         replay
           ? "<p>One UTC clock drives all enabled layers. The trailing window includes observations up to the displayed time. Older points fade. Stations show the latest report per site, and the solar trace marks the latest X-ray reading in the window. Missing samples do not imply zero activity. At 1×, one second advances ten minutes.</p>"
           : ""
       }
       ${
         orbits
           ? "<p>Replay of SGP4 estimates. Markers and paths use the same orbital samples relative to rotating Earth. Solid lines show elapsed tracks and fainter lines show the remaining path. Select a spacecraft, then choose Orbit view for up to one period at true altitude. SDO’s inclined orbit traces a figure eight. Close-up follows the vehicle. The camera uses modeled heights and slows playback to 15 simulated seconds per second. Earth view restores your earlier speed. Models are illustrative and enlarged. Compact mode exaggerates low orbits and compresses high ones. True scale on the Cesium globe uses the modeled heights above the WGS84 ellipsoid. The 2D map shows ground tracks. GOES stays close to a fixed longitude. The mission profiles link to agency descriptions. Orbit period is estimated from the element set’s mean motion. The reset icon beside the zoom controls restores the camera.</p>"
           : ""
       }
       ${refs
         .map(
           (r) =>
             `<h3>${r.source_url ? `<a target="_blank" rel="noopener noreferrer" href="${esc(r.source_url)}">${esc(
               r.name || r.agency,
             )} ${icon("arrow-up-right", 15)}</a>` : esc(r.title)}</h3><p>${esc(r.description)}</p>`,
         )
         .join("")}
       ${table}
       ${
         lighting
           ? '<h3>Sunlight</h3><p>Earth’s lighting follows the selected UTC time using the <a href="https://aa.usno.navy.mil/faq/sun_approx" target="_blank" rel="noopener">US Naval Observatory approximation</a>. Local Sun angles exclude refraction and terrain. Coordinates stay in this view. Now uses your device clock.</p>'
           : ""
       }
       ${overview
         ? '<p>The Sun and Moon follow the displayed UTC time at their natural sizes and distances. The Moon’s illuminated phase changes with time. Both appear when the camera faces their part of the sky.</p>'
         : ""}
       ${
         system
           ? "<p>The Sun and Earth are shown at illustrative sizes and separation. The solar surface is a fixed 2012 image. Select a GOES reading to see which side of Earth faced the Sun at measurement time. The X-ray data do not locate individual flares. The one-way light time is an estimate between centers.</p>"
           : ""
       }
       <h3>Imagery & credits</h3>
       ${typeof blueMarble !== "undefined" && blueMarble
         ? '<p>The map and globe show <a href="https://science.nasa.gov/earth/earth-observatory/blue-marble-next-generation/base-topography-bathymetry/" target="_blank" rel="noopener">NASA Blue Marble</a> by Reto Stöckli, NASA Earth Observatory. The nearest available 2004 composite follows the UTC replay month. It provides seasonal context. Observation times refer to the scientific layers.</p>'
         : ""}
       ${overview
         ? '<p>Moon texture: James Hastings-Trew / <a href="http://planetpixelemporium.com/planets.html" target="_blank" rel="noopener noreferrer">JHT’s Planetary Pixel Emporium</a>, distributed with CesiumJS.</p>'
         : ""}
       ${typeof placeCredit !== "undefined" && !solar ? `<p>${placeCredit}</p>` : ""}
       ${typeof terrainCredit !== "undefined" && !offlineImagery ? `<p>The 3D globe uses ${terrainCredit} via
         <a href="https://registry.opendata.aws/terrain-tiles/" target="_blank" rel="noopener noreferrer">AWS Open Data</a>.
         Elevation is approximate and changes with tile resolution. The surface is a static reference and can predate eruptions.
         Heights are resampled at natural scale, with negative elevations shown at sea level.
         Close views use fixed northwest lighting to highlight slopes.</p>
         <details><summary>Elevation data sources</summary><p>
         USGS provides 3DEP, GMTED2010 and SRTM. ETOPO1 comes from NOAA NCEI.
         The EU funded the Copernicus data used for EU-DEM. ArcticDEM uses DigitalGlobe imagery
         with NSF support under awards 1043681, 1559691 and 1542736.
         Regional sources include INEGI Continental Relief (Mexico, 2016), © Kartverket (Norway),
         © offene Daten Österreichs (DGM Österreich), the Open Government Licence – Canada,
         © Commonwealth of Australia (Geoscience Australia, 2017),
         © Environment Agency copyright or database right (UK, 2015, all rights reserved)
         and Crown copyright © 2011 Land Information New Zealand and the New Zealand Government (all rights reserved).</p></details>` : ""}
       <p>Static NASA Earth Observatory Blue Marble (2004) and Black Marble (2016), water mask by Matt Eason, borders by Natural Earth. Resized <a target="_blank" href="https://www.solarsystemscope.com/textures/">Solar System Scope clouds</a> under <a target="_blank" href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>. Cloud cover is static. Star panorama by <a href="https://svs.gsfc.nasa.gov/4851/" target="_blank" rel="noopener">NASA Goddard Scientific Visualization Studio and ESA/Gaia/DPAC</a>. ${typeof archiveTiles !== "undefined" && archiveTiles?.url ? `Regional imagery from ${archiveTiles.credit}. ` : ""}${typeof offlineImagery !== "undefined" && offlineImagery
         ? "This view uses local imagery."
         : "Zooming into the Cesium globe or 2D map requests Sentinel-2 imagery from EOX. This static 2016 mosaic is for geographic context."} Night lights and clouds fade at close range to reveal the surface. The solar globe uses a NASA JPL STEREO/SDO 304 Å composite from 2012.</p>
        ${model.snapshotUrl ? "<p>Choose the dashboard polling interval in History. Provider coverage and collection times vary.</p>" : ""}
       ${model.snapshot ? `<small>Icechunk snapshot · ${esc(model.snapshot)}</small>` : ""}`,
    );
  }
  function timeline() {
    const span = end * step;
    const ticks = Math.min(7, Math.ceil(span / (span <= 86400000 ? 3600000 : 86400000)));
    const labels = Array.from(
      { length: ticks + 1 },
      (_, i) =>
        `<span style="left:${(i * 100) / ticks}%">${dateLabel(start + i * span / ticks, span <= 86400000 ? "time" : "date")}</span>`,
    ).join("");
    return `<section id="timeline" class="panel">
        <div class="playback">${btn("rewind", "Go back one hour", "chevrons-left")}
            ${btn("play", "Play replay", "play")}${btn(
              "forward",
              "Go forward one hour",
              "chevrons-right",
            )}
            <select aria-label="Playback speed" title="${embed ? "Simulated seconds per real second" : "At 1×, one second plays ten minutes of orbit time"}" id="speed">${[...new Set([
              0.025, 0.25, 1, 5, 20, 60, speed,
            ])].sort((a, b) => a - b)
              .map(
                (s) =>
                  `<option value="${s}" ${s === speed ? "selected" : ""}>${
                    embed ? `${number(s * 600)} s/s` : s === 0.025 ? "15 s/s" : s + "×"
                  }</option>`,
              )
              .join("")}</select>
        </div>
        <div class="scrub"><input id="time" aria-label="Replay time" type="range" min="0" max="${end}" step="any" value="${cursor}"><div class="dates">${labels}</div></div>
        <div class="stamp"><div id="clock"></div><small>UTC</small></div>
    ${btn("hide-time","Hide replay controls","x")}</section>`;
  }
  function setPlay(value) {
    if (playing === value) return;
    playing = value;
    $("#toggle-time")?.classList.toggle("running", value);
    const button = $("#play");
    button.innerHTML = icon(value ? "pause" : "play", 20);
    button.title = value ? "Pause replay" : "Play replay";
    button.setAttribute("aria-label", button.title);
    if (value) {
      if (cursor >= end) cursor = 0;
      lastTick = performance.now();
      animation = requestAnimationFrame(tick);
    } else cancelAnimationFrame(animation);
  }
  function tick(now) {
    if (!playing) return;
    const previous = start + cursor * step;
    const elapsed = Math.max(0, now - lastTick);
    cursor += (clamp(now - lastTick, 0, 100) * 600 * speed) / step;
    lastTick = now;
    if (cursor > end) cursor = 0;
    replay?.advance(previous, start + cursor * step, elapsed, 600 * speed);
    render();
    animation = requestAnimationFrame(tick);
  }
  function scrub(value) {
    if (now) useClock(false);
    cursor = clamp(value, 0, end);
    setPlay(false);
    render();
  }
  function satelliteMarkup(s) {
    return `<button class="craft" id="craft-${s.id}" title="Explore ${esc(
      s.name,
    )}" style="--tone:${groupColor(s.group)}" aria-label="Inspect ${esc(s.name)}">
      <svg viewBox="-25 -17 50 34" width="44" height="32" fill="none">
        <path d="M-21 0H21" stroke="#d8dce4" stroke-width="2"/>
        <g fill="#1b447d" stroke="#9dc8ff" stroke-width=".7">
          <rect x="-23" y="-5.5" width="15" height="11"/><rect x="8" y="-5.5" width="15" height="11"/></g>
        <path d="M-18-5v10m5-10v10M13-5v10m5-10v10M-23 0h15M8 0h15" stroke="#8cb7ee" stroke-width=".6"/>
        <path d="M-6-5L0-9L6-6V6L-5 7Z" fill="#ffcf83" stroke="white" stroke-width=".7"/>
        <path d="M0-3L6-6V6L0 7Z" fill="#a06031"/><path d="M-6-5L0-9L6-6L0-3Z" fill="#f9faf9"/>
        <path d="M0 5V11" stroke="white" stroke-width="2"/>
        <path d="M-6 13Q-3 4 6 12Z" fill="#e7ecff"/>
      </svg><span><i></i>${esc(s.name)}</span></button>`;
  }

  function groupList() {
    groupBrowser({
      panel: $("#panel"), groups, sats: fleet, ground, tab, hidden, enabledGround, groupColor,
      showPaths, expanded, select, search: bodySearch,
      changeTab(value) { tab = value; expanded = null; },
      expand(value) { expanded = value; },
      togglePaths() { showPaths = !showPaths; },
      refresh(search) {
        bodySearch = search;
        groupList();
        render();
      },
    });
  }
  function coordinates(lat, lon) {
    return `${Math.abs(lat).toFixed(2)}°${lat < 0 ? "S" : "N"} \u00a0 ${Math.abs(lon).toFixed(2)}°${
      lon < 0 ? "W" : "E"
    }`;
  }
  function togglePanel(open) {
    if (sidebar) return sidebar.pin(open);
    $("#panel").hidden = !open;
    $("#open").hidden = open;
    $("#open").setAttribute("aria-expanded", String(open));
    globe?.update();
  }
  function bindObservationPanel() {
    $("#open").setAttribute("aria-controls", "panel");
    $("#open").onclick = () => togglePanel(true);
    if ($("#collapse")) $("#collapse").onclick = () => {
      togglePanel(false);
      $("#open").focus();
    };
    wide = matchMedia("(min-width:801px)");
    togglePanel(wide.matches);
    wide.onchange = () => togglePanel(wide.matches);
  }
  function health(id) {
    return model.application
      ? { healthUrl: model.application.health?.(id), healthPage: "soh/" + id }
      : { healthUrl: bodyHealthUrl(id, { embedded: !!pages, query, period: model.period, snapshot: model.snapshot }) };
  }
  function missionDetails(sat) {
    const { mission, elements } = sat;
    return bodyDetails({
      ...sat, kind: "satellite", untracked: !sat.positions, elements, description: mission?.summary, url: mission?.url,
      instruments: mission?.instruments || (sat.instruments || []).map(code => ({ code })),
    }, {
      track: sat.positions && groundTrackPeriod(sat, step) ? groundTrackChart() : "",
      ...health(sat.id), studies, link,
    });
  }
  function updateOrbit([lon, lat, alt]) {
    const altitude = $("#altitude");
    if (!altitude) return;
    const location = $("#coordinates");
    const km = number(Math.round(alt)) + " km";
    const where = coordinates(lat, lon);
    if (altitude.textContent !== km) altitude.textContent = km;
    if (location.textContent !== where) location.textContent = where;
    const stamp = $("#position-time");
    if (stamp) stamp.textContent = "At replay time · " + dateLabel(start + cursor * step) + " UTC";
    return groundTrack?.(frame, lon, lat);
  }
  function aimAtOrbit(sat) {
    const [lat, lon] = orbitCenter(sat, frame, step);
    globe.setView(lat, lon);
    globe.fit();
  }
  function follow(sat, orbit = false) {
    if (!globe?.track) return;
    const closeUp = sat && !orbit;
    orbitFocus = orbit ? sat : null;
    $("#space").classList.toggle("orbit-focus", !!orbitFocus);
    $("#orbit-view").textContent = orbitFocus ? "Close-up" : "Orbit view";
    if (closeUp && !globe.following) {
      // Slow down for a close pass. At the overview speed a polar orbit
      // can take under two seconds. Restore that speed on returning to Earth.
      overviewSpeed = speed;
      $("#speed").value = speed = Math.min(speed, 0.025);
    } else if (!closeUp && globe.following) {
      $("#speed").value = speed = overviewSpeed;
    }
    if (sat) {
      hidden.delete(sat.group);
      selected = sat.id;
      if (replay && !wide.matches) togglePanel(false);
    }
    $("#flight-nav").hidden = !sat;
    if (sat) $("#craft-name").textContent = sat.name;
    $(".caption").textContent = closeUp
      ? "Modeled altitude · Illustrative spacecraft"
      : orbitFocus
      ? "SGP4 estimate · True altitude · One orbit relative to Earth"
      : trueScale
      ? "SGP4 estimates · Heights to scale · Icons enlarged"
      : "SGP4 estimates · Altitudes scaled";
    globe.track(closeUp ? sat : null);
    if (orbitFocus) aimAtOrbit(sat);
  }
  function returnToEarth() {
    selected = null;
    follow(null);
    if (replay && (fleet.length || ground.length)) {
      groupList();
      togglePanel(wide.matches);
    }
    render();
  }
  function hop(increment) {
    const i = sats.indexOf(orbitFocus || globe.following);
    select(sats[(i + increment + sats.length) % sats.length].id, true, !!orbitFocus);
  }
  function select(id, focus = false, orbit = false) {
    if (root.classList.contains("unobstructed")) $("#clear-view").click();
    if (typeof id === "string" && id.startsWith("sample:")) {
      setPlay(false);
      const { layer, row } = replay.sample(id);
      if (embed) {
        // A linked layer asks the notebook, and shows its answer. Others mark locally.
        if (!earthView?.select(layer.key, row.key)) {
          replay.pick(replay.picked === id ? null : id);
          render();
        }
        return;
      }
      const instant = [row.time, row.end].filter(Number.isFinite)
        .map((ms) => new Date(ms).toISOString().replace("T", " ").replace("Z", " UTC")).join(" – ");
      const topic = layer.study ?? layer.key;
      // The outline stays marked after its details close.
      replay.pick(row.outline ? id : null);
      render();
      showDialog(
        layer.title,
        `<h3>${esc(layer.source.variable)}</h3>
        <div class="metric" style="color:${layer.color}">${number(row.value)} <small>${esc(
          layer.source.unit,
        )}</small></div>
        <p>${esc(row.label)}<br>${instant}<br>${coordinates(row.lat, row.lon)}</p>
        <p>${esc(layer.source.agency)} · ${esc(layer.source.description)}</p>
        ${eventMetadata(row)}
        ${["fire", "earthquake"].includes(topic) ? nearbyReplay(row) : ""}
        ${
          studies?.[topic]
            ? link(
                topic,
                "Open " + esc(layer.study ? studies[topic].title : layer.title) + " notebook " + icon("arrow-right", 15),
                "study-link",
              )
            : ""
        }`,
      );
      return;
    }
    const sat = fleet.find((s) => s.id === id);
    const tracked = !!sat?.positions;
    if (tracked && frame === null) {
      showDialog(sat.name, "<p>No satellite track at this time. Move the replay to a covered interval.</p>");
      return;
    }
    if (tracked) geography?.clear();
    else if (sat && (globe?.following || orbitFocus)) follow(null);
    if (!studies) {
      if (sat) {
        if (hidden.delete(sat.group)) {
          groupList();
          render();
        }
        const [lon, lat] = orbitPosition(sat, frame);
        if (!flat && globe.track) follow(sat, orbit);
        else (flat ? map : globe).setView(lat, lon);
      } else if (rows[id])
        showDialog(
          rows[id].label,
          `<p>${number(rows[id].value)} ${esc(source.unit)} · ${dateLabel(rows[id].time)} UTC</p>`,
        );
      return;
    }
    selected = id;
    const panel = $("#panel");
    let title, html, lat, lon;
    if (sat) {
      hidden.delete(sat.group);
      if (tracked) [lon, lat] = orbitPosition(sat, frame);
      title = sat.name;
      html = missionDetails(sat);
    } else {
      const [g, i] = String(id).split(":");
      const rec = study ? rows[+id] : ground[g].records[i];
      if (study && rec.time) {
        reading = rec;
        setAnalysisParameter("row", id);
        now = false;
        highlight?.(reading);
      }
      title = study ? model.title : rec.label;
      ({ lat, lon } = rec);
      const atTime = rec.platform
        ? link(
            "",
            icon("satellite", 16) + "Replay " + esc(rec.platform) + icon("arrow-right", 15),
            "study-link",
            "?sat=" + encodeURIComponent(rec.platform) + "&amp;t=" + rec.time,
          )
        : "";
      html = `<h3>${esc(rec.label)}</h3>
         ${
           rec.time
             ? `<div class="metric">${number(rec.value)} <small>${esc(
                 study ? source.unit : ground[g].unit,
               )}</small></div>
         <p>${dateLabel(rec.time)} UTC</p>`
             : ""
         }
         ${lat != null ? `<p>${coordinates(lat, lon)}</p>` : ""}
         ${eventMetadata(rec)}
         ${nearbyReplay(rec)}
         ${
           study ? atTime + compareLayers(rec.time, "Compare layers at this time") : ""
         }`;
      if (overview) html = bodyDetails({
        ...ground[g], ...rec, kind: "ground", group: ground[g].name, url: ground[g].url || ground[g].source_url,
        instruments: rec.instruments ?? ground[g].instruments,
      }, {
        position: lat != null && lon != null ? coordinates(lat, lon) : "Not available",
        ...health(rec.id), studies, link,
      });
    }
    if (solarNotebook) {
      showDialog(title, html);
      return;
    }
    if (story) {
      if (focus && lat != null) (flat ? map : globe).setView(lat, lon);
      render();
      showDialog(title, html);
      return;
    }
    togglePanel(true);
    panel.scrollTop = 0;
    panel.innerHTML = `<div class="detail${sat || overview ? " mission" : ""}"><button id="back">${icon("arrow-left", 16)} ${
      overview ? "Bodies" : "All observations"
    }</button>
      <h2>${esc(title)}</h2>${html}</div>`;
    panel.onclick = null;
    $("#back").onclick = () => {
      if (tracked && !flat && globe?.track) {
        returnToEarth();
        return;
      }
      selected = null;
      if (study) setAnalysisParameter("row", null);
      if (study && !solar) {
        reading = undefined;
        now = true;
      }
      overview ? groupList() : studyPanel();
      if (overview) togglePanel(true);
      render();
    };
    const trackHost = panel.querySelector(".ground-track");
    groundTrack = trackHost ? mountGroundTrack(trackHost, sat, step) : null;
    if (tracked && !flat && globe.track) follow(sat, orbit);
    else if (focus && lat != null) (flat ? map : globe).setView(lat, lon);
    render();
  }
  function studyPanel() {
    const peak = rows.findIndex((r) => r.value === max);
    const explorer = lightning ? lightningExplorer({ link, query }) : "";
    $("#panel").innerHTML = studySummary(model, { legend, min, max, peak, compareLayers, explorer });
    refreshChart?.();
    $("#peak").onclick = () => select(peak, true);
    if ($("#collapse")) $("#collapse").onclick = () => {
      togglePanel(false);
      $("#open").focus();
    };
    $("#threshold").value = filter;
    $("#threshold").oninput = (e) => {
      filter = Math.min(max, +e.target.value);
      if (reading && reading.value < filter) {
        setAnalysisParameter("row", null);
        now = true;
        reading = undefined;
      }
      if (!solarNotebook) render();
      refreshChart();
    };
    $("#records").onclick = () => {
      const items = rows
        .map((r, i) => ({ ...r, i }))
        .filter((r) => r.value >= filter)
        .sort((a, b) => b.value - a.value);
      showDialog(
        source.variable,
        `<p>${number(
          items.length,
        )} records · highest first</p><div class="scroll"><table><thead><tr><th>Observation</th><th>UTC</th><th>${esc(
          source.unit,
        )}</th></tr></thead><tbody>
          ${items
            .map(
              (r) =>
                `<tr><td><button data-index="${r.i}">${esc(r.label)}</button></td><td>${dateLabel(
                  r.time,
                )}</td><td>${number(r.value)}</td></tr>`,
            )
            .join("")}</tbody></table></div>`,
      );
      $("dialog tbody").onclick = (e) => {
        const b = e.target.closest("button");
        if (b) {
          $("dialog").close();
          select(+b.dataset.index, true);
        }
      };
    };
  }
  // A small, discrete palette keeps the tile sprite cache bounded.
  const ramp =
    kind === "weather"
      ? ["#5881ef", "#53c6ff", "#98efdb", "#ffe6a4", "#ff974f", "#f75351"]
      : ["#6c82ad", color, "#fff2a9"];
  const nonlinear = kind === "fire" || kind === "lightning";
  const legend =
    "linear-gradient(90deg," +
    ramp
      .map((c, i) => {
        const boundary = (j) => 100 * Math.pow(j / ramp.length, nonlinear ? 2 : 1);
        return c + " " + boundary(i) + "% " + boundary(i + 1) + "%";
      })
      .join(",") +
    ")";
  function intensity(value) {
    const p = (value - min) / (max - min || 1);
    const t = nonlinear ? Math.sqrt(p) : p;
    return clamp(Math.floor(t * ramp.length), 0, ramp.length - 1);
  }
  const measurementPoints = rows
    .map((r, id) => ({
      id,
      lat: r.lat,
      lon: r.lon,
      color: study ? ramp[intensity(r.value)] : color,
      value: r.value,
      radius: 1.8 + 3.3 * Math.sqrt((r.value - min) / (max - min || 1)),
      label: r.label + " · " + number(r.value) + " " + source.unit,
    })).filter((r) => r.lat != null);
  const sites = ground.map((g, j) =>
    g.records.map((r, i) => ({
      ...r,
      id: j + ":" + i,
      color: j ? "#ffbe5e" : "#7df2c9",
      radius: j ? 3.4 : 2.5,
    })),
  );
  let hits = [];
  function drawPoints(ctx, points) {
    hits = [];
    for (const p of points) {
      const { x, y, visible } = globe.project(p.lon, p.lat);
      if (!visible) continue;
      hits.push({ ...p, x, y });
      if (p.symbol) {
        drawObservation(ctx, p, x, y);
        continue;
      }
      const radius = selected === p.id ? 8 : p.radius;
      ctx.beginPath();
      ctx.arc(x, y, radius, 0, 7);
      ctx.fillStyle = p.color;
      ctx.fill();
      ctx.strokeStyle = "#ffffffce";
      ctx.lineWidth = 0.85;
      ctx.stroke();
    }
  }
  // Outlines share one routine in both projections, so they look and pick alike.
  let shapes = [], areas = [];
  function drawAreas() {
    areas = [];
    if (!shapes.length) return;
    const { project, worldWidth: world } = flat ? map.placeView(map.paths) : globe;
    const ctx = (flat ? map : globe).paths.getContext("2d");
    const width = $("#scene").clientWidth;
    ctx.save();
    // The map paints its observations first. Keep them above the areas.
    if (flat) ctx.globalCompositeOperation = "destination-over";
    for (const shape of shapes) {
      const points = flat ? flatRing(shape.ring) : shape.ring;
      // The two vertices that close a ring around a pole are not part of its outline.
      const edge = points === shape.ring ? points.length : points.length - 2;
      const ring = points.map(([lat, lon]) => project(lon, lat));
      if (!flat && !ring.every((p) => p.visible)) continue;
      const xs = ring.map((p) => p.x);
      const first = flat ? Math.ceil(-Math.max(...xs) / world) : 0;
      const last = flat ? Math.floor((width - Math.min(...xs)) / world) : 0;
      for (let i = first; i <= last; i++) {
        const copy = i ? ring.map(({ x, y }) => ({ x: x + i * world, y })) : ring;
        drawOutline(ctx, shape, copy, edge);
        areas.push({ ...shape, ring: copy });
      }
    }
    ctx.restore();
  }
  function areaAt(el, e) {
    const b = el.getBoundingClientRect();
    return areas.findLast(({ ring }) => insideRing(ring, e.clientX - b.left, e.clientY - b.top));
  }
  function showTip(p, e) {
    const out = $("#tip");
    out.hidden = !p || !!e.buttons;
    if (!out.hidden) {
      out.textContent = p.label;
      out.style.top = e.clientY + 12 + "px";
      out.style.left = clamp(e.clientX + 12, 5, root.clientWidth - out.offsetWidth - 5) + "px";
    }
  }
  // The map finds its own observations first, and shows its tip over one.
  function bindMapAreas(el) {
    let press;
    const hit = (e) => el.querySelector(".map-tip").hidden && !e.target.closest("button, a") && areaAt(el, e);
    el.addEventListener("pointerdown", (e) => {
      press = [e.clientX, e.clientY];
    });
    el.addEventListener("mousemove", (e) => {
      const area = hit(e);
      if (area) el.style.cursor = "pointer";
      showTip(area, e);
    });
    el.addEventListener("mouseleave", () => {
      $("#tip").hidden = true;
    });
    el.addEventListener("click", (e) => {
      const dragged = press && Math.hypot(e.clientX - press[0], e.clientY - press[1]) > 5;
      const area = !dragged && hit(e);
      if (area) select(area.id);
    });
  }
  function scaleHeight(km) {
    // Compact mode scales heights only. Preserve each modeled ground position.
    return orbitRadius(km, trueScale || !!orbitFocus || !!globe?.following);
  }
  function drawPath(ctx, coords, color, width = 1) {
    ctx.beginPath();
    let pen = false;
    for (const [lon, lat, h] of coords) {
      const { x, y, visible } = globe.project(lon, lat, scaleHeight(h));
      if (visible) {
        if (pen) ctx.lineTo(x, y);
        else ctx.moveTo(x, y);
      }
      pen = visible;
    }
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.stroke();
  }
  function useClock(current) {
    if (timed) {
      setPlay(false);
      if (current && (globe?.following || selected != null)) returnToEarth();
      root.classList.toggle("present", current);
      sidebar?.sync();
      $("#timeline").hidden = current || !root.classList.contains("time-open");
      $("#toggle-time").hidden = current;
      $("#present").hidden = !current;
    }
    now = current;
    highlight?.(now ? null : reading);
    render();
  }
  function focusLocation(lat, lon) {
    if (globe.following || orbitFocus) returnToEarth();
    if (trueScale) $("#height-mode").click();
    if (system) switchSolar("earth");
    globe.setView(lat, lon);
  }
  function switchSolar(mode) {
    sceneMode = mode;
    for (const b of document.querySelectorAll("[data-body]")) {
      const active = mode === b.dataset.body;
      b.classList.toggle("active", active);
      b.setAttribute("aria-pressed", String(active));
    }
    $("#clouds").hidden = mode === "sun";
    $(".caption").textContent =
      mode === "sun"
        ? "NASA JPL · 304 Å · 2012 composite"
        : mode === "earth"
        ? "NASA Blue Marble · Black Marble"
        : "Sizes and distance are schematic · Sun imagery from 2012";
    globe.setMode(mode);
    terrain?.bind(globe.earthView, mode === "earth");
  }
  function mapTime() {
    return now ? Date.now() : timed ? start + cursor * step : reading.time;
  }
  function render() {
    if (suspended || (flat && !map) || (!flat && !globe)) return;
    if (embed) {
      earthView?.save(capture());
      // Charts linked to the view follow its time, from the first drawing on.
      if (timed && !now) earthView?.cursor(Math.round(start + cursor * step));
    }
    const time = mapTime();
    if (flat) map.setTime?.(time);
    if (timed && !now) {
      frame = trackAt ? trackAt(time) : cursor;
      if (frame === null && sats.some(s => s.id === selected)) return returnToEarth();
      const t = $("#time");
      t.value = cursor;
      const unavailable = frame === null ? " · No satellite tracks" : "";
      const stamp = dateLabel(time) + " UTC" + unavailable;
      if ($("#compact-time").textContent !== stamp) $("#compact-time").textContent = stamp;
      t.style.setProperty("--progress", (100 * cursor) / end + "%");
      const date = new Date(time);
      $("#clock").innerHTML = `<span>${dateLabel(
        time,
        "date",
      )}, ${date.getUTCFullYear()}</span> ${date.toISOString().slice(11, 19)}${unavailable}`;
      t.setAttribute("aria-valuetext", date.toISOString());
    }
    let ctx;
    if (!flat) {
      globe.paint?.(time, timed && now);
      geography?.draw();
      daylight?.update(time, now, timed || !!reading);
      if (solar) {
        if (system && globe.setMode) {
          const sun = sunAt(time);
          $("#sun-distance").textContent = `${sun.distanceAU.toFixed(3)} AU · ${lightTime(
            sun.distanceAU,
          )} light time`;
          $("#sun-moment").textContent = `${
            now ? "Now" : number(reading.value) + " " + source.unit
          } · ${dateLabel(time)} UTC`;
          $("#sun-now").hidden = now;
        }
        return;
      }
      if (globe.following) {
        hits = areas = [];
        updateOrbit(orbitPosition(globe.following, frame));
        return;
      }
      ctx = globe.paths.getContext("2d");
      ctx.clearRect(0, 0, globe.paths.width, globe.paths.height);
      if (timed && now) {
        hits = areas = [];
        return;
      }
    }
    shapes = [];
    const points = measurementPoints.filter(
      (p) => p.value >= filter && (!storyGroup || storyGroup.has(p.id)),
    );
    // At geosynchronous scale even a few screen-sized markers cover Earth.
    // Keep the layer selections intact for the return to the overview.
    if (!orbitFocus) {
      for (const j of enabledGround) points.push(...sites[j]);
      replay?.append(points, time, shapes);
      if (embed) showCoverage(time);
    }
    const lines = [];
    if (!flat) {
      drawAreas();
      drawPoints(ctx, points);
    }
    const spots = [];
    for (const s of sats) {
      const marker = document.getElementById("craft-" + s.id);
      if (!visibleSatellite(s)) {
        if (marker) marker.hidden = true;
        continue;
      }
      const pos = orbitPosition(s, frame),
        [lon, lat, alt] = pos;
      const tone = groupColor(s.group);
      if (selected === s.id) updateOrbit(pos);
      if (showPaths || orbitFocus) {
        const { past, future } = orbitPath(s, frame, step, selected === s.id);
        if (flat) {
          lines.push({ color: tone, coords: past.map(([x, y]) => [y, x]) });
          lines.push({ color: tone + "73", coords: future.map(([x, y]) => [y, x]) });
        } else {
          drawPath(
            ctx,
            past,
            tone + (selected === s.id ? "fa" : "9a"),
            selected === s.id ? 2 : 1.1,
          );
          ctx.setLineDash([3, 5]);
          drawPath(ctx, future, tone + (selected === s.id ? "c0" : "73"), selected === s.id ? 1.7 : 1);
          ctx.setLineDash([]);
        }
      }
      if (flat) {
        points.push({ id: s.id, lat, lon, color: tone, radius: 5, label: s.name });
      } else {
        const p = globe.project(lon, lat, scaleHeight(alt));
        marker.hidden =
          !p.visible ||
          p.x < 0 ||
          p.y < 0 ||
          p.x > $("#scene").clientWidth ||
          p.y > $("#scene").clientHeight;
        marker.classList.toggle("near-earth", trueScale && alt < 30000);
        if (marker.hidden) continue;
        const x = p.x,
          y = p.y;
        const shift = clamp(x, 52, $("#scene").clientWidth - 52) - x;
        const above = y > $("#scene").clientHeight - (orbitFocus ? 125 : 62);
        marker.style.transform = `translate(${x}px,${y}px)`;
        marker.classList.toggle("above", above);
        marker.classList.toggle("picked", s.id === selected);
        marker.style.setProperty("--angle", ((lat * 0.28 + lon * 0.35) % 42) + "deg");
        const label = marker.querySelector("span");
        label.style.left = shift + "px";
        label.hidden =
          spots.some(([a, b]) => Math.abs(a - x) < 85 && Math.abs(b - y) < 52) && selected !== s.id;
        spots.push([x, y]);
      }
    }
    if (flat) {
      map.draw(points, lines);
      drawAreas();
    }
  }

  function layout() {
    const { clientWidth: w, clientHeight: h } = $("#scene");
    // Globe, imagery and marker coordinates all use the map column's bounds.
    if (globe?.following) {
      const spare = Math.max(0, w - 0.93 * h);
      const shift = globe.following.positions[0][2] > 30000 ? Math.min(spare / 3, h * 0.08) : 0;
      return { x: w / 2 + shift, y: h * 0.49, r: h * 0.385 };
    }
    if ((trueScale || orbitFocus) && !now) {
      const altitude = apogees.get(orbitFocus) ?? maxAltitude;
      const stackedControls = orbitFocus && w <= 800;
      const availableRadius = Math.min(w / 2 - 48, h / 2 - (stackedControls ? 88 : 42));
      return {
        x: w / 2,
        y: h * (stackedControls ? 0.47 : 0.51),
        r: Math.max(10, availableRadius / scaleHeight(altitude)),
      };
    }
    return {
      x: w / 2,
      y: h * 0.49,
      r: Math.min(w * 0.30, h * (orbits ? 0.355 : 0.425)),
    };
  }
  function switchMode(isFlat) {
    if (isFlat && timed && now) useClock(false);
    const activeCraft = overview && sats.find((s) => s.id === selected);
    if (isFlat && (globe?.following || orbitFocus)) follow(null);
    flat = isFlat;
    $("#tiles").hidden = !flat;
    $(".caption").hidden = flat;
    if (orbits) $("#height-mode").hidden = flat;
    $("#space").hidden = flat;
    $("#toTiles")?.classList.toggle("active", flat);
    $("#toGlobe")?.classList.toggle("active", !flat);
    if ($("#clouds")) $("#clouds").hidden = flat;
    if ($("#sunlight")) $("#sunlight").hidden = flat;
    if ($("#settings-toggle")) $("#settings-toggle").hidden = flat && !replay?.layers.length;
    if (flat && !map) {
      map = createTiles($("#tiles"), {
        lat: center[0],
        lon: center[1],
        zoom: embed && Number.isFinite(model.zoom) ? Math.round(model.zoom) : kind === "lightning" ? 3 : 2,
        time: mapTime(),
        texture: textures.day,
        onSelect: (id) => select(id),
        onSettled: (drawn) => { $("#space").dataset.settled = String(drawn); },
      });
      // The map repaints its canvas before it reports a move.
      map.onViewChange(() => {
        drawAreas();
        if (embed) earthView?.save(capture());
      });
      // Leaving right after a pan must not lose its end.
      if (embed) map.onViewSettled(() => earthView?.settle());
      bindMapAreas($("#tiles"));
    } else if (!flat && !globe) {
      const el = $("#space");
      const factory = system
        ? createSolarSystem
        : !solar && typeof createSpaceView === "function"
        ? createSpaceView
        : createGlobe;
      globe = factory(el, {
        solar,
        celestial: overview,
        center,
        layout,
        change: render,
        sats,
        visibleSatellite,
        position: (s) => orbitPosition(s, frame),
        scaleHeight,
        onTerrainView: terrain?.update,
      });
      // A drag of the globe ends with the pointer. Save its last position then.
      if (embed) el.addEventListener("pointerup", () => earthView?.settle());
      if (system) {
        if (globe.setMode) {
          for (const b of document.querySelectorAll("[data-body]"))
            b.onclick = () => switchSolar(b.dataset.body);
          $("#sun-now").onclick = () => useClock(true);
          switchSolar(sceneMode);
        } else {
          $(".modes").hidden = $("#solar-readout").hidden = $("#settings-toggle").hidden = true;
          $(".caption").textContent = "2012 composite · Sun + Earth requires WebGL 2";
        }
      }
      // Applying a stored cloud preference immediately repaints the scene.
      // Mount the spacecraft markers before that first render.
      if (!solar) $(".markers").innerHTML = sats.map(satelliteMarkup).join("");
      if (!clouds && (!solar || globe.setMode)) globe.clouds(false);
      if (solar) return globe.update();
      let press;
      for (const s of sats) document.getElementById("craft-" + s.id).onclick = (e) => {
        // Keyboard activation and wheel-to-follow remain available; pointer
        // activation shares the same drag threshold as observation markers.
        const activate = e.detail === 0 || (press && (e.pointerId === undefined || e.pointerId === press[2]));
        press = null;
        if (activate) select(s.id);
      };
      const nearest = (e) => {
        const b = el.getBoundingClientRect();
        let match,
          best = Infinity;
        for (const p of hits) {
          const d = Math.hypot(e.clientX - b.left - p.x, e.clientY - b.top - p.y);
          if (d <= Math.max(6, p.radius) && d <= best) {
            best = d;
            match = p;
          }
        }
        return match ?? areaAt(el, e);
      };
      el.addEventListener("pointerdown", (e) => {
        if (e.isPrimary === false) return;
        press = e.button === 0 ? [e.clientX, e.clientY, e.pointerId] : null;
      });
      function cancelDragClick(e) {
        if (press && e.pointerId === press[2] && Math.hypot(e.clientX - press[0], e.clientY - press[1]) > 5) press = null;
      }
      el.addEventListener("pointerup", cancelDragClick);
      el.addEventListener("pointercancel", (e) => {
        if (e.pointerId === press?.[2]) press = null;
      });
      el.addEventListener("pointermove", (e) => {
        cancelDragClick(e);
        showTip(nearest(e), e);
      });
      el.addEventListener("pointerleave", () => {
        $("#tip").hidden = true;
      });
      el.addEventListener("click", (e) => {
        if (!press || e.target.closest("button, a")) return;
        const p = nearest(e);
        if (p) select(p.id);
      });
    }
    if (!solar) terrain?.bind(globe, !flat);
    geography?.bind(flat ? map : globe);
    if (activeCraft) {
      if (!flat && globe.track) follow(activeCraft, !!orbitFocus);
      else {
        const [lon, lat] = orbitPosition(activeCraft, frame);
        (flat ? map : globe).setView(lat, lon);
      }
    }
    if (!flat) globe.update();
    else render();
  }

  function activeStormProduct() {
    const key = $("#storm-source")?.value;
    return model.products?.find((p) => p.key === key && p.kind === "storms" && p.storms);
  }
  function bindToolbar() {
    if ($("#info")) $("#info").onclick = about;
    unbindClear = bindClearView(() => {
      sidebar?.sync();
      globe?.update();
    });
    if (!studies) return;
    if (plots) {
      root.insertAdjacentHTML("beforeend", plots);
      if ($("#finding-jump")) $("#finding-jump").onclick = () =>
        $(".finding")?.scrollIntoView({block:"start", behavior:"smooth"});
      $("#more-plots").onclick = () =>
        root.lastElementChild.scrollIntoView({ block: "start", behavior: "smooth" });
    }
    if ($("#products"))
      $("#products").onclick = () =>
        showProducts(model, activeStormProduct(), { showDialog, link });
    unbindHeader = bindHeader();
    if ($("#week-status")) bindWeeks(model, showDialog);
    $("#fullscreen").onclick = async () => {
      try {
        if (document.fullscreenElement) await document.exitFullscreen();
        else await document.documentElement.requestFullscreen();
      } catch {
        showDialog(
          "Fullscreen",
          "<p>Open the local atlas in a separate browser tab to use fullscreen.</p>",
        );
      }
    };
  }
  function setup() {
    const chartOnly = ["timeseries", "histogram"].includes(kind);
    root.style.setProperty("--accent", color);
    if (chartOnly) {
      root.innerHTML = `<div class="standalone"><h2>${esc(source.variable)} · ${esc(
        source.unit,
      )}</h2><div id="chart"></div></div>`;
      chartView($("#chart"), rows, kind, color, source.unit);
      return;
    }
    root.classList.toggle("embedded", !studies);
    root.classList.toggle("notebook-view", embed);
    root.classList.toggle("composite", !!replay);
    root.classList.toggle("science", study || storm);
    root.classList.toggle("storm", storm);
    root.classList.toggle("lightning-notebook", lightning && !report);
    root.classList.toggle("story", story);
    root.classList.toggle("solar-disk", disk);
    root.scrollTop = 0;
    root.classList.toggle("volcanology", volcano);
    root.classList.remove("soh-notebook", "true-scale", "present", "time-open", "bodies-open", "bodies-pinned", "unobstructed");
    root.classList.toggle("brief", report);
    root.classList.toggle("solar-system", system);
    const top =
      (studies ? header() : "") +
      (study ? notebookViews(model, { link, query, view, storm, report }) :
        storm ? scienceHeading(model) : overview ? coverageNotice(model.period) : "");
    if (lightning && !report && ((lightningEvents && !model.storms) || (!lightningEvents && !rows.length))) {
      root.innerHTML = top + `<div class="dashboard-core"><div id="scene">
        ${btn("open", "Show lightning explorer", "panel-right-open", "panel")}
        <p class="period-notice">${lightningEvents ? "No storm events are available for this time range." : "No observations in this time range. Choose another range in History."}</p>
        </div><aside id="panel" class="panel" aria-label="Lightning explorer">${lightningExplorer({ link, query, events: lightningEvents })}</aside></div><dialog></dialog>`;
      bindToolbar();
      bindObservationPanel();
      return;
    }
    if (study && !volcano && !solarNotebook && !storm && !rows.length) {
      root.innerHTML = top + '<p class="period-notice">No observations in this time range. Choose another range in History.</p><dialog></dialog>';
      bindToolbar();
      return;
    }
    if (report) {
      root.innerHTML = top + '<main id="briefing"></main><dialog></dialog>';
      bindToolbar();
      disposePlayer = mountReport(model, query, view);
      return;
    }
    if (solarNotebook && story) {
      const flux = `<section class="panel flux-card"><h2>GOES X-ray flux · ${esc(source.unit)}</h2>
        <div id="flux-chart"></div><small>Whole-disk flux · Each point is a sampled interval peak, not a distinct flare.</small></section>`;
      const trace = visible => {
        if (visible.length) chartView($("#flux-chart"), visible, "timeseries", color, source.unit,
          i => select(rows.indexOf(visible[i])), true, model.period);
      };
      root.innerHTML = top + storyLayout(model, flux) + "<dialog></dialog>";
      bindToolbar();
      disposePlayer = mountStory(model, { chapter: Number(query.get("chapter")) || 1,
        select, show: indices => trace(indices ? rows.filter((_, i) => indices.has(i)) : rows) }).destroy;
      return;
    }
    if (solarNotebook) {
      root.innerHTML = top + (model.kp?.days.length ? forecastWeek(model.kp.days, model.solarEvents.forecast) : "")
        + (model.kp ? planetaryKp(model.kp) : "")
        + (disk ? solarDiskLayout(model.solarEvents, model.kp) : "<p>Flare catalog unavailable for this snapshot.</p>")
        + (rows.length ? `<div class="dashboard-core solar-readings"><aside id="panel" class="panel"></aside>${studyCharts(model)}</div>` : "")
        + "<dialog></dialog>";
      bindToolbar();
      if (model.solarWind) mountSolarWind(model.solarWind);
      if (disk) disposePlayer = mountSolarDisk(model.solarEvents, { query, showDialog, playback: model.solarPlayback });
      if (rows.length) {
        refreshChart = () => {
          highlight = drawStudy(model, filter, select);
          highlight?.(reading);
        };
        studyPanel();
        const index = Number(query.get("row"));
        if (query.has("row") && Number.isInteger(index) && rows[index]?.value >= filter) select(index);
      }
      return;
    }
    if (volcano) {
      root.innerHTML = top + volcanoLayout(model.volcanology) + "<dialog></dialog>";
      bindToolbar();
      if (model.volcanology)
        disposePlayer = mountVolcano(model.volcanology, {
          showDialog, coordinates, query, link: studies && (!pages || pages.overview) ? link : null,
        });
      return;
    }
    if (storm) {
      const sources = stormSources(model.storms, model.products);
      const explorer = lightning ? lightningExplorer({ link, query, events: true }) : "";
      root.innerHTML = top + stormLayout(sources, { explorer }) + "<dialog></dialog>";
      bindToolbar();
      disposePlayer = mountStorm(sources, { showDialog, coordinates, query, observations: lightning });
      if (lightning) bindObservationPanel();
      return;
    }
    const scene = `
      <div id="scene">
        <div id="space"></div><div id="tiles" hidden></div>
        ${
          study && !story
            ? btn("open", lightning ? "Show lightning explorer" : "Show observations", lightning ? "panel-right-open" : "panel-left-open", "panel")
            : ""
        }
        ${
          orbits
            ? `<div id="flight-nav" class="panel" hidden>${btn(
                "previous-sat",
                "Previous satellite",
                "chevron-left",
              )}${
                replay && studies
                  ? '<button id="craft-name" title="Toggle mission details" aria-controls="panel"></button>'
                  : '<span id="craft-name"></span>'
              }<button id="orbit-view">Orbit view</button>
              <button id="return-earth" class="return-earth">${icon(
                "earth",
                16,
              )}Earth view</button>${btn("next-sat", "Next satellite", "chevron-right")}</div>`
            : ""
        }
        ${timed ? `<button id="toggle-time" class="panel" aria-controls="timeline" aria-label="Replay controls">
          ${icon("play",14)}Replay<span id="compact-time"></span>${icon("chevron-up",14)}</button>` : ""}
        ${
          solar || embed
            ? ""
            : `<div class="panel modes"><button id="toGlobe" title="3D Globe" aria-label="3D Globe">${icon(
                "globe",
                16,
              )}3D Globe</button><button id="toTiles" title="2D Map" aria-label="2D Map">${icon("map", 16)}2D Map</button></div>`
        }
        ${
          system
            ? `<div class="panel modes"><button data-body="pair">Sun + Earth</button><button data-body="sun">Sun</button><button data-body="earth">Earth</button></div>
        <div id="solar-readout"><div id="sun-distance"></div><strong id="sun-moment"></strong> <button id="sun-now" hidden>Now</button></div>`
            : ""
        }
        ${!solar || system ? mapSettings({ replay, lighting, clouds, orbits }) : ""}
        <div class="tools"><div class="panel">${btn("plus", "Zoom in", "plus")}${btn(
          "minus",
          "Zoom out",
          "minus",
        )}</div>
        <div class="panel">
          <button class="icon" id="terrain" hidden aria-label="Terrain and tilt" title="Terrain and tilt · Shift + drag">${icon("mountain", 17)}Tilt</button>
          ${btn("reset", "Reset view", "focus")}
        </div></div>
        <div class="caption">${
          solar
            ? "NASA JPL · 304 Å · 2012"
            : orbits
            ? "SGP4 estimates · Altitudes scaled"
            : "NASA Blue Marble · Natural Earth"
        }</div>
        ${studies || embed ? "" : btn("info", "About this visualization", "info", "panel") + btn("clear-view", "Hide floating controls", "eye-off", "panel")}
        ${timed ? timeline() : ""}
        ${embed ? '<output class="map-coverage" hidden></output>' + (replay?.legend() ?? "") : ""}
        <output id="tip" hidden></output>
      </div>`;
    const content = story
      ? storyLayout(model, scene)
      : study
      ? `<div class="dashboard-core">${scene}<aside id="panel" class="panel"></aside></div>${studyCharts(
          model,
        )}`
      : bodies
      ? `<div id="workspace">
          ${studies ? "" : btn("bodies-toggle", "Show bodies", "panel-left-open")}
          <aside class="panel" id="panel" aria-label="Bodies" inert></aside>${scene}</div>`
      : scene;
    root.innerHTML = `${top}${content}
      ${
        timed
          ? '<section id="present" class="panel" hidden><strong>Now</strong><span id="present-stamp"></span><small>Archived layers paused</small><button id="archive">Return to replay</button></section>'
          : ""
      }
      <dialog></dialog>`;
    bindToolbar();
    if (orbits) {
      $("#return-earth").onclick = returnToEarth;
      $("#orbit-view").onclick = () => follow(orbitFocus || globe.following, !orbitFocus);
      $("#previous-sat").onclick = () => hop(-1);
      $("#next-sat").onclick = () => hop(1);
    }
    if (orbits)
      $("#height-mode").onclick = () => {
        trueScale = !trueScale;
        root.classList.toggle("true-scale", trueScale);
        $("#height-mode").setAttribute("aria-checked", String(trueScale));
        $(".caption").textContent = trueScale
          ? "SGP4 estimates · Heights to scale · Icons enlarged"
          : "SGP4 estimates · Altitudes scaled";
        globe.fit();
      };
    if (timed) bindMapMenus(replay, render);
    if (!story && (study || bodies)) {
      if (bodies) {
        sidebar = bindBodiesSidebar();
        groupList();
      } else {
        studyPanel();
        bindObservationPanel();
      }
      if (bodies) {
        wide = matchMedia("(min-width:740px)");
        togglePanel(wide.matches);
        wide.onchange = () => togglePanel(wide.matches);
      }
    }
    $("#plus").onclick = () => (flat ? map : globe).zoomBy(1);
    $("#minus").onclick = () => (flat ? map : globe).zoomBy(-1);
    $("#reset").onclick = () => {
      geography?.clear();
      if (!embed) replay?.pick(null);
      const sat = sats.find((s) => s.id === selected);
      if (orbitFocus) aimAtOrbit(orbitFocus);
      else if (sat && (flat || !globe?.track)) {
        const [lon, lat] = orbitPosition(sat, frame);
        (flat ? map : globe).setView(lat, lon);
      } else (flat ? map : globe).reset();
    };
    if (lighting) {
      daylight = createDaylight({ timed, useClock, focus: focusLocation });
      daylightTimer = setInterval(() => {
        if (now && !flat && !suspended && !document.hidden) render();
      }, 10000);
    }
    bindMapSettings(render);
    if ($("#clouds"))
      $("#clouds").onclick = () => {
        clouds = !clouds;
        globe.clouds(clouds);
        $("#clouds").setAttribute("aria-checked", String(clouds));
        try {
          localStorage.setItem("orbital.clouds", clouds ? "on" : "off");
        } catch {
          /* In-memory toggle still works. */
        }
      };
    if (!solar) {
      if (typeof createGeography === "function") geography = createGeography({
        scene: $("#scene"),
        initial: model.place,
        focusInitial: !embed,
        beforeFocus() {
          if (globe?.following || orbitFocus || sats.some(s => s.id === selected)) returnToEarth();
          if (trueScale) $("#height-mode").click();
        },
      });
      if (!embed) {
        $("#toGlobe").onclick = () => switchMode(false);
        $("#toTiles").onclick = () => switchMode(true);
      }
    }
    if (timed) {
      $("#archive").onclick = () => useClock(false);
      $("#time").oninput = (e) => scrub(+e.target.value);
      $("#play").onclick = () => setPlay(!playing);
      $("#rewind").onclick = () => scrub(cursor - 3600000 / step);
      $("#forward").onclick = () => scrub(cursor + 3600000 / step);
      $("#speed").onchange = (e) => {
        speed = +e.target.value;
      };
    }
    if (study && !story) {
      refreshChart = () => {
        highlight = drawStudy(model, filter, select);
        highlight?.(now ? null : reading);
      };
      refreshChart();
    }
    if (typeof createTerrainControls === "function" && (!solar || system)) terrain = createTerrainControls();
    if (!suspended) openView();
  }
  function openView() {
    switchMode(flat);
    if (study && !story && query.has("row")) {
      const index = Number(query.get("row"));
      if (Number.isInteger(index) && rows[index]?.value >= filter) select(index, true);
    }
    if (!solar && !flat && !story && !query.has("sat") && query.has("lat") && query.has("lon")) {
      const lat = Number.parseFloat(query.get("lat"));
      const lon = Number.parseFloat(query.get("lon"));
      const km = Number(query.get("height_km"));
      const tilt = Number(query.get("tilt"));
      const heading = Number(query.get("heading"));
      if (Math.abs(lat) <= 90 && Math.abs(lon) <= 180)
        globe.setView(lat, lon, Number.isFinite(km) ? km : undefined,
          Number.isFinite(tilt) ? tilt : 0, Number.isFinite(heading) ? heading : 0);
    }
    if (story) {
      const storyView = mountStory(model, {
        chapter: Number(query.get("chapter")) || 1,
        select: (i) => select(i, true),
        show: (indices, peak) => {
          setAnalysisParameter("row", null);
          storyGroup = indices;
          selected = null;
          reading = rows[peak];
          now = false;
          if (!solar && indices) (flat ? map : globe).setView(reading.lat, reading.lon);
          render();
        },
      });
      highlight = storyView.highlight;
      disposePlayer = storyView.destroy;
    }
    if (timed && lighting && query.get("now") === "1") {
      if (flat) switchMode(false);
      useClock(true);
      const sun = sunAt(Date.now());
      focusLocation(sun.lat, sun.lon);
      return;
    }
    if (overview) {
      const target = query.get("sat");
      const platform = fleet.find((s) => s.name === target || s.id === target || s.aliases?.includes(target));
      const t = (Number(query.get("t")) - start) / step;
      if (t >= 0 && t <= end) {
        cursor = t;
        render();
      }
      if (platform) select(platform.id, true, view === "orbit");
      else if (query.has("body")) {
        for (const [g, group] of ground.entries()) {
          const i = group.records.findIndex(record => record.id === query.get("body"));
          if (i < 0) continue;
          enabledGround.add(g);
          tab = "ground";
          expanded = group.name;
          select(`${g}:${i}`, true);
          break;
        }
      }
      if (query.get("play") === "1") {
        $("#toggle-time").click();
        setPlay(true);
      }
    }
  }
  // Enough to rebuild this view after a reload, a calendar change or a Marimo rerun.
  function capture() {
    const camera = (flat ? map : globe)?.camera?.();
    if (!camera) return null;
    const craft = overview && sats.find((s) => s.id === selected);
    return {
      view: flat ? "tiles" : "globe", ...camera,
      time: timed && !now ? Math.round(start + cursor * step) : null,
      ...(replay && { hours: replay.hours, visible: Object.fromEntries(replay.layers.map((l) => [l.key, l.visible])) }),
      ...(craft && { satellite: craft.id, orbit: !!orbitFocus }),
    };
  }
  // Where and when another Earth view can start: the camera, or the chosen satellite.
  function place() {
    const state = capture();
    if (!state) return null;
    const craft = overview && frame !== null && sats.find((s) => s.id === selected);
    if (craft) [state.lon, state.lat] = orbitPosition(craft, frame);
    return { lat: state.lat, lon: state.lon, zoom: craft ? 4 : state.zoom, time: state.time };
  }
  const located = (p) => Math.abs(p?.lat) <= 90 && Math.abs(p?.lon) <= 540;
  function seek(time) {
    const value = (time - start) / step;
    if (timed && Number.isFinite(time) && value >= 0 && value <= end) cursor = value;
  }
  function restore(state) {
    if (!state || typeof state !== "object" || (!map && !globe)) return;
    if (replay) {
      replay.setVisible(state.visible);
      replay.hours = state.hours;
    }
    seek(state.time);
    if (!embed && ["globe", "tiles"].includes(state.view) && (state.view === "tiles") !== flat)
      switchMode(state.view === "tiles");
    const same = state.view === (flat ? "tiles" : "globe");
    if (overview && sats.some((s) => s.id === state.satellite)) select(state.satellite, true, !!state.orbit);
    else if (located(state) && flat) map.focusPlace(state.lat, state.lon, Number.isFinite(state.zoom) ? Math.round(state.zoom) : map.getZoom());
    else if (located(state) && same && Number.isFinite(state.height_km))
      globe.setView(state.lat, state.lon, state.height_km, state.tilt ?? 0, state.heading ?? 0);
    else if (located(state)) globe.focusPlace(state.lat, state.lon, state.zoom);
    render();
  }
  // The place and time that Overview handed over, once.
  function begin(start) {
    if (!located(start) || (!map && !globe)) return;
    seek(start.time);
    const zoom = Number.isFinite(start.zoom) ? start.zoom : 4;
    (flat ? map : globe).focusPlace(start.lat, start.lon, flat ? Math.round(zoom) : zoom);
    render();
  }
  function showCoverage(time) {
    const shown = replay.layers.filter((l) => l.visible && l.available !== false);
    const status = (l) => coverageAt(l, time, replay.hours);
    const notice = $(".map-coverage");
    notice.hidden = !shown.length || shown.some((l) => status(l) === "covered");
    if (!notice.hidden) notice.textContent = `No coverage at ${dateLabel(time)} UTC`;
  }
  // A notebook's selections mark their records. A new choice stops replay and brings
  // the record into the trailing window.
  earthView?.onState(({ layer, state, focus }, fresh) => {
    replay.mark(earthView.marks());
    const row = fresh && state.status === "selected" && replay.record(layer, state.id);
    if (row) {
      setPlay(false);
      const time = start + cursor * step;
      const trail = row.end === undefined
        ? row.time <= time && row.time > time - replay.hours * 3600000
        : row.time <= time && row.end > time - replay.hours * 3600000;
      if (!trail) seek(row.time);
      if (focus) focusEarthRecord(flat ? map : globe, row);
    }
    render();
  });
  // Leaving for a notebook keeps the built view, its camera and its layers.
  function suspend() {
    if (suspended) return;
    setPlay(false);
    suspended = true;
    // Cesium stops refining a hidden scene.
    $("#space").hidden = true;
  }
  // The first return to a page that opened on a notebook builds the view from `state`.
  function resume(state) {
    if (!suspended) return;
    suspended = false;
    if (!map && !globe) {
      openView();
      return restore(state);
    }
    $("#space").hidden = flat;
    if (flat) render();
    else globe.update();
  }
  setup();
  const handle = { suspend, resume, capture, restore, place, begin, query };
  model.application?.mount(handle);
  return Object.assign(() => {
    unbindHeader?.();
    unbindClear?.();
    sidebar?.destroy();
    playing = false;
    cancelAnimationFrame(animation);
    clearInterval(daylightTimer);
    daylight?.destroy();
    disposePlayer?.();
    if (wide) wide.onchange = null;
    geography?.destroy();
    map?.destroy();
    globe?.destroy();
  }, { handle });
}

// A notebook's Earth view starts where its reader left it in this tab. Opened
// from Overview, it starts once at Overview's place and time instead.
async function mountEarthView(model) {
  const connection = connectEarthView(model.embed);
  const { saved, start } = await connection.opened;
  const focus = model.embed.focus ?? null;
  const opening = earthStart(saved, start, focus);
  const save = connection.save;
  connection.save = (state) => state && save({ ...state, seed: opening.seed, focus });
  const { handle } = mountAtlas(model, connection);
  // Browser checks read the view and its selections through this.
  globalThis.earthView = { ...handle, marks: connection.marks };
  if (opening.begin) handle.begin(opening.begin);
  else if (opening.restore) handle.restore(opening.restore);
  else if (model.view === "globe" && Number.isFinite(model.zoom))
    handle.begin({ lat: model.center[0], lon: model.center[1], zoom: model.zoom });
}

// Sidebar sections switch within the current notebook; native links still
// support copied URLs, opening another tab and the exported hash router.
function mountServedNotebook(model) {
  let unmount = mountAtlas(model);
  if (model.kind !== "lightning") return;
  function navigate() {
    const open = $("#panel") && !$("#panel").hidden;
    unmount?.();
    unmount = mountAtlas(model);
    if (open && $("#open") && !$("#open").hidden) $("#open").click();
  }
  root.addEventListener("click", event => {
    const tab = event.target.closest("a[data-lightning-tab]");
    if (!tab || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (tab.classList.contains("active")) return;
    history.pushState(history.state, "", tab.href);
    navigate();
    $(".lightning-tab.active")?.focus();
  });
  window.addEventListener("popstate", navigate);
}

if (pages) {
  let unmount;
  root.addEventListener("click", event => {
    if (event.target.closest("a[data-lightning-tab].active") && event.button === 0
        && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) event.preventDefault();
  });
  function navigate() {
    const explorerOpen = root.classList.contains("lightning-notebook") && $("#panel") && !$("#panel").hidden;
    unmount?.();
    const page = exportedNotebook(pages, initial, location.hash);
    document.title = "Constellation Insights · " + (page.title || "Overview");
    unmount = mountAtlas(page);
    if (explorerOpen && page.kind === "lightning" && $("#open") && !$("#open").hidden) $("#open").click();
  }
  window.addEventListener("hashchange", navigate);
  navigate();
} else if (initial.studies && !initial.replay && typeof scienceHeading === "undefined") {
  // A running notebook server can still have an earlier HTML shell cached
  // while serving the current scripts from disk. Load missing study assets.
  const styles = document.createElement("link");
  styles.rel = "stylesheet";
  styles.href = new URL("science.css", document.currentScript.src);
  const controls = document.createElement("script");
  controls.src = new URL("science.js", document.currentScript.src);
  controls.onload = () => mountServedNotebook(initial);
  document.head.append(styles, controls);
} else if (initial.embed) {
  mountEarthView(initial);
} else if (initial.application?.load && !initial.application.active?.()) {
  // A notebook address never gets here, so it downloads no globe engine.
  initial.application.load().then(() => mountServedNotebook(initial));
} else mountServedNotebook(initial);
