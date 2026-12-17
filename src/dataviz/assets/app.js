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

  function filter() {
    const terms = search.value.trim().toLowerCase().split(/\s+/);
    let count = 0;
    for (const link of links) {
      const name = link.textContent.toLowerCase();
      link.hidden = !terms.every((word) => name.includes(word));
      if (!link.hidden) count++;
    }
    status.textContent = count ? "" : "No matching notebooks";
  }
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
    filter();
    panel.hidden = false;
    toggle.setAttribute("aria-expanded", "true");
    document.addEventListener("pointerdown", closeOutside, true);
    document.addEventListener("focusin", closeOutside);
    panel.querySelector("#notebook-results").scrollTop = 0;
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
function mountAtlas(model) {
  let closeNotebooks;
  let wide, refreshChart, highlight, disposePlayer, daylight, daylightTimer, terrain;
  const query = new URLSearchParams(pages ? location.hash.split("?")[1] : location.search);
  const view = query.get("view") ?? model.defaultView;
  const story = !!model.story && view === "story";
  const disk = !!model.solarEvents && view === "flares";
  let storyGroup;
  const storm =
    !story &&
    !!model.storms &&
    (model.kind === "storm" || (view ?? (model.preferWeekly ? "weekly" : "storm")) !== "weekly");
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
    system = solar && !disk && kind !== "sun" && typeof createSolarSystem === "function",
    lighting = !volcano && !storm && (!solar || system) && typeof createDaylight === "function",
    overview = kind === "overview",
    study = !!studies && !overview;
  const sats = orbits?.satellites || [],
    groups = [...new Set(sats.map((s) => s.group))];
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
  const tones = new Map(sats.map((s) => [s.group, s.color]));
  const groupColor = (key) => tones.get(key) || palette[groups.indexOf(key) % palette.length];
  const replay = model.replay && createReplay(model.replay);
  const timed = !!(replay || orbits);
  let now = !timed,
    reading,
    sceneMode = "pair";
  const start = model.replay?.start ?? Date.parse(orbits?.start);
  const step = (orbits?.step_seconds ?? 60) * 1000;
  const end = replay ? (model.replay.end - start) / step : sats[0]?.positions.length - 1;
  const min = Math.min(...rows.map((r) => r.value)),
    max = Math.max(...rows.map((r) => r.value));
  let frame = Math.max(0, end - (14 * 3600000) / step),
    playing = false,
    speed = replay ? 5 : 1,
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
    tab = replay ? "layers" : "satellites",
    expanded,
    selected,
    filter = min;
  const hidden = new Set(),
    enabledGround = new Set();
  const visibleSatellite = (s) => !hidden.has(s.group) && (!orbitFocus || orbitFocus === s);
  const link = (slug, text, cls = "", query = "") =>
    `<a class="${cls}" href="${
      pages ? "#" + (slug || "overview") : "/" + (slug ? slug + "/" : "")
    }${query}">${text}</a>`;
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
  const plots = !study || story ? "" : model.solarEvents
    ? solarPlots(model.solarEvents)
    : !solar ? studyPlots(model, { storm }) : "";
  function header() {
    const current = studies[kind] ?? { title: "Science notebooks", icon: "grid-2x2", color: "var(--gold)" };
    const glyph = (s) =>
      `<span class="notebook-icon" style="color:${esc(s.color)}">${icon(s.icon, 17)}</span>`;
    return `<header>
        ${link(
          "",
          `<svg viewBox="0 0 40 40" width="35" height="35" fill="none">
          <circle cx="20" cy="20" r="13.4" stroke="#5cdeff" stroke-width="2.4"/>
          <ellipse cx="20" cy="20" rx="20.5" ry="6.4" stroke="#5cdeff" stroke-width="2" transform="rotate(-36 20 20)"/>
          <circle cx="34.5" cy="9" r="3.2" fill="white" stroke="#08111f"/></svg>Orbital`,
          "brand",
        )}
        <nav id="notebook-nav" aria-label="Notebooks">
          ${link("", icon("globe", 17) + "Overview", overview ? "active" : "")}
          <div class="notebook-switch">
            <button aria-expanded="false" aria-controls="notebook-picker"
              aria-label="Switch notebooks · ${esc(current.title)}">
              ${glyph(current)}<span class="notebook-title">${esc(current.title)}</span>${icon("chevron-down", 15)}
            </button>
            <div id="notebook-picker" hidden>
              <label>${icon("search", 16)}<input type="search" placeholder="Find a notebook"
                aria-label="Find a notebook" aria-controls="notebook-results" autocomplete="off"></label>
              <div id="notebook-results">
                ${Object.entries(studies).map(([key, s]) =>
                  link(
                    key,
                    glyph(s) + esc(s.title) + (key === kind ? icon("check", 15) : ""),
                    key === kind ? "active" : "",
                    story && key !== "volcanology" ? "?view=story" : "",
                  ),
                ).join("")}
                <div role="status"></div>
              </div>
            </div>
          </div>
        </nav>
        <div class="actions">${plots ? btn("more-plots", "Scroll to science plots", "chart-no-axes-column") : ""}${model.products?.length ? productsButton() : ""}${btn("info", "About the data", "info")}${btn(
          "fullscreen",
          "Toggle fullscreen",
          "maximize",
        )}</div>
    </header>`;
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
           ? '<p>Each dot appears at the first recorded event of a GOES-19 flash. Choose a tail to keep it visible for that many minutes. The saved regions are fixed geographic windows and can cover multiple storm cells. <a href="https://www.nssl.noaa.gov/education/svrwx101/lightning/detection/" target="_blank" rel="noopener">NOAA GLM</a> observes total lightning and cannot tell whether a flash reached the ground. The weekly sample is a separate, sparse dataset.</p>'
           : ""
       }
       ${
         story
           ? "<p>Each chapter uses the notebook’s weekly selection. Selecting a bar shows its records on the map and highlights them in the comparison plot. Faint points preserve the rest of the sample for context. The outlined point marks the peak or your chosen reading. Earth’s lighting follows that time until you choose Now.</p>"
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
           ? "<p>Seven-day replay of SGP4 estimates. Markers and paths use the same orbital samples relative to rotating Earth. Solid lines show elapsed tracks and fainter lines show the remaining path. Select a spacecraft, then choose Orbit view for a full period at true altitude. SDO’s inclined orbit traces a figure eight. Close-up follows the vehicle. The camera uses modeled heights and slows playback to 15 simulated seconds per second. Earth view restores your earlier speed. Models are illustrative and enlarged. Compact mode exaggerates low orbits and compresses high ones. True scale on the Cesium globe uses the modeled heights above the WGS84 ellipsoid. The 2D map shows ground tracks. GOES stays close to a fixed longitude. The mission profiles link to agency descriptions. Orbit period is estimated from the element set’s mean motion. The reset icon beside the zoom controls restores the camera.</p>"
           : ""
       }
       ${refs
         .map(
           (r) =>
             `<h3><a target="_blank" rel="noopener noreferrer" href="${esc(r.source_url)}">${esc(
               r.name || r.agency,
             )} ${icon("arrow-up-right", 15)}</a></h3><p>${esc(r.description)}</p>`,
         )
         .join("")}
       ${table}
       ${
         lighting
           ? '<h3>Sunlight</h3><p>Earth’s lighting follows the selected UTC time using the <a href="https://aa.usno.navy.mil/faq/sun_approx" target="_blank" rel="noopener">US Naval Observatory approximation</a>. Local Sun angles exclude refraction and terrain. Coordinates stay in this view. Now uses your device clock.</p>'
           : ""
       }
       ${
         system
           ? "<p>The Sun and Earth are shown at illustrative sizes and separation. The solar surface is a fixed 2012 image. Select a GOES reading to see which side of Earth faced the Sun at measurement time. The X-ray data do not locate individual flares. The one-way light time is an estimate between centers.</p>"
           : ""
       }
       <h3>Imagery & credits</h3>
       ${typeof terrainCredit !== "undefined" ? `<p>The 3D globe uses ${terrainCredit} via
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
       <p>Static NASA Earth Observatory Blue Marble (2004) and Black Marble (2016), water mask by Matt Eason, borders by Natural Earth. Resized <a target="_blank" href="https://www.solarsystemscope.com/textures/">Solar System Scope clouds</a> under <a target="_blank" href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>. Cloud cover is static. Star panorama by <a href="https://svs.gsfc.nasa.gov/4851/" target="_blank" rel="noopener">NASA Goddard Scientific Visualization Studio and ESA/Gaia/DPAC</a>. Zooming into the Cesium globe or 2D map requests Sentinel-2 imagery from EOX. This static 2016 mosaic is for geographic context. Night lights and clouds fade at close range to reveal the surface. The solar globe uses a NASA JPL STEREO/SDO 304 Å composite from 2012.</p>
       ${model.snapshotUrl ? "<p>This dashboard checks for newly published data every minute. Provider coverage and collection times vary.</p>" : ""}
       ${model.snapshot ? `<small>Icechunk snapshot · ${esc(model.snapshot)}</small>` : ""}`,
    );
  }
  function timeline() {
    const labels = Array.from(
      { length: 8 },
      (_, i) =>
        `<span style="left:${(i * 100) / 7}%">${dateLabel(start + i * 86400000, "date")}</span>`,
    ).join("");
    return `<section id="timeline" class="panel">
        <div class="playback">${btn("rewind", "Go back one hour", "chevrons-left")}
            ${btn("play", "Play seven-day replay", "play")}${btn(
              "forward",
              "Go forward one hour",
              "chevrons-right",
            )}
            <select aria-label="Playback speed" title="At 1×, one second plays ten minutes of orbit time" id="speed">${[
              0.025, 0.25, 1, 5, 20, 60,
            ]
              .map(
                (s) =>
                  `<option value="${s}" ${s === speed ? "selected" : ""}>${
                    s === 0.025 ? "15 s/s" : s + "×"
                  }</option>`,
              )
              .join("")}</select>
        </div>
        <div class="scrub"><input id="time" aria-label="Replay time" type="range" min="0" max="${end}" step="any" value="${frame}"><div class="dates">${labels}</div></div>
        <div class="stamp"><div id="clock"></div><small>UTC</small></div>
    </section>`;
  }
  function setPlay(value) {
    if (playing === value) return;
    playing = value;
    const button = $("#play");
    button.innerHTML = icon(value ? "pause" : "play", 20);
    button.title = value ? "Pause seven-day replay" : "Play seven-day replay";
    button.setAttribute("aria-label", button.title);
    if (value) {
      if (frame >= end) frame = 0;
      lastTick = performance.now();
      animation = requestAnimationFrame(tick);
    } else cancelAnimationFrame(animation);
  }
  function tick(now) {
    if (!playing) return;
    frame += (clamp(now - lastTick, 0, 100) * 600 * speed) / step;
    lastTick = now;
    if (frame > end) frame = 0;
    render();
    animation = requestAnimationFrame(tick);
  }
  function scrub(value) {
    if (now) useClock(false);
    frame = clamp(value, 0, end);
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
    const sat = tab === "satellites",
      layers = tab === "layers";
    const groupsHTML = groups
      .map((g) => {
        const members = sats.filter((s) => s.group === g);
        return `<div class="group ${
          hidden.has(g) ? "muted" : ""
        }"><button class="row" data-group="${esc(g)}">
        <i style="--tone:${groupColor(g)}"></i>${esc(g)}<small>${members.length}</small>${icon(
          expanded === g ? "chevron-up" : "chevron-down",
          14,
        )}</button>
        <button class="icon" data-eye="${esc(g)}" aria-label="Toggle ${esc(
          g,
        )}" aria-pressed="${!hidden.has(g)}">${icon(
          hidden.has(g) ? "eye-off" : "eye",
          16,
        )}</button></div>
        ${
          expanded === g
            ? members
                .map(
                  (s) =>
                    `<button class="child" data-sat="${s.id}">${icon("satellite", 16)}${esc(
                      s.name,
                    )} ${icon("crosshair", 15)}</button>`,
                )
                .join("")
            : ""
        }`;
      })
      .join("");
    const sites = ground
      .map(
        (g, i) => `<div class="ground"><button class="row" data-ground="${i}"><i style="--tone:${
          i ? "#ffbe5e" : "#7df2c9"
        }"></i>
      ${esc(g.name)}<small>${g.records.length}</small>${icon(
        enabledGround.has(i) ? "eye" : "eye-off",
        16,
      )}</button>
      <p>${esc(g.description)}</p>${link(
        g.study,
        studies[g.study].title + icon("arrow-right", 14),
      )}</div>`,
      )
      .join("");
    const panel = $("#panel");
    const switchSatellites = `<button id="all-sats" role="switch" aria-checked="${
      hidden.size !== groups.length
    }">${icon("satellite", 17)}Show satellites<b></b></button>`;
    panel.innerHTML = `<div class="panel-heading"><h2>${icon("layers", 19)}${
      layers ? "Map layers" : "Data sources"
    }</h2>${btn("collapse", "Hide sources", "panel-left-close")}</div>
      ${
        sats.length || ground.length
          ? `<div class="tabs">
        <button class="${layers ? "active" : ""}" id="layers">Layers</button>
        ${sats.length ? `<button class="${sat ? "active" : ""}" id="sats">Satellites</button>` : ""}
        ${
          ground.length
            ? `<button class="${tab === "ground" ? "active" : ""}" id="sites">Ground</button>`
            : ""
        }
      </div>`
          : ""
      }
      <div class="source-list">${layers ? replay.controls() : sat ? groupsHTML : sites}</div>
      ${
        layers && !sats.length
          ? ""
          : `<div class="panel-foot">${
              layers
                ? switchSatellites
                : sat
                ? `<button id="trails" role="switch" aria-checked="${showPaths}">${icon(
                    "orbit",
                    17,
                  )}Orbit paths <b></b></button>`
                : `<button id="clear">Hide all stations</button>`
            }</div>`
      }`;
    if (layers) replay.bind(render);
    panel.onclick = (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      const { group, eye, sat, ground } = b.dataset;
      if (b.id === "collapse") {
        togglePanel(false);
        return;
      }
      if (b.id === "layers") tab = "layers";
      if (b.id === "all-sats") {
        if (hidden.size === groups.length) hidden.clear();
        else groups.forEach((g) => hidden.add(g));
      }
      if (b.id === "sats") tab = "satellites";
      if (b.id === "sites") tab = "ground";
      if (b.id === "clear") enabledGround.clear();
      if (b.id === "trails") showPaths = !showPaths;
      if (eye) hidden.has(eye) ? hidden.delete(eye) : hidden.add(eye);
      if (group) expanded = expanded === group ? null : group;
      if (ground != null)
        enabledGround.has(+ground) ? enabledGround.delete(+ground) : enabledGround.add(+ground);
      if (sat) {
        select(sat, true);
        return;
      }
      const y = b.closest(".tabs") ? 0 : $(".source-list").scrollTop;
      groupList();
      $(".source-list").scrollTop = y;
      render();
    };
  }

  function coordinates(lat, lon) {
    return `${Math.abs(lat).toFixed(2)}°${lat < 0 ? "S" : "N"} \u00a0 ${Math.abs(lon).toFixed(2)}°${
      lon < 0 ? "W" : "E"
    }`;
  }
  function togglePanel(open) {
    $("#panel").hidden = !open;
    $("#open").hidden = open;
    if (replay) $("#compact-layers").hidden = open;
    if (orbits && studies) {
      const mission = sats.find((s) => s.id === selected);
      $("#craft-name").setAttribute("aria-expanded", String(open));
      const label = mission ? "Show mission details" : "Show data sources";
      $("#open").title = label;
      $("#open").setAttribute("aria-label", label);
      $("#open").innerHTML = icon(mission ? "satellite" : "layers");
    }
    globe?.update();
  }
  function missionDetails(sat) {
    const { mission, elements } = sat;
    const sensors = mission?.instruments || sat.instruments.map((code) => ({ code }));
    const orbit = [];
    if (elements?.MEAN_MOTION > 0) {
      const minutes = 1440 / elements.MEAN_MOTION;
      const period =
        minutes >= 120
          ? Math.floor(Math.round(minutes) / 60) + " h " + (Math.round(minutes) % 60) + " min"
          : minutes.toFixed(1) + " min";
      orbit.push(["Orbit period", period]);
    }
    if (Number.isFinite(elements?.INCLINATION))
      orbit.push(["Inclination", number(elements.INCLINATION) + "°"]);
    // Snapshots published before notebook links were configurable only have science tags.
    const destinations = sat.related_notebooks ?? (sat.phenomena || []).map((page) => ({ page }));
    const related = destinations.map(({ page, title, query, url }) => {
      if (url && /^https:\/\//i.test(url))
        return `<a class="study-link" href="${esc(url)}" target="_blank" rel="noopener noreferrer">${icon("file-text", 16)}${esc(title)}${icon("arrow-up-right", 14)}</a>`;
      if (!Object.hasOwn(studies, page)) return "";
      const label = icon(studies[page].icon, 16) + esc(title || studies[page].title) + icon("arrow-right", 14);
      return link(page, label, "study-link", query ? "?" + esc(query) : "");
    }).join("");
    return `<div class="mission-meta">${esc(sat.agency)} · ${esc(sat.group)}</div>
      ${
        mission?.summary
          ? `<p class="mission-copy">${esc(mission.summary)}</p>
        <a class="mission-source" target="_blank" rel="noopener noreferrer" href="${esc(
          mission.url,
        )}">Mission overview ${icon("arrow-up-right", 14)}</a>`
          : ""
      }
      <div class="orbit-facts">
        <div><small>Altitude</small><strong id="altitude"></strong></div>
        <div><small>Ground position</small><strong id="coordinates"></strong></div>
        ${orbit
          .map(([label, value]) => `<div><small>${label}</small><strong>${value}</strong></div>`)
          .join("")}
      </div>
      ${groundTrackPeriod(sat, step) ? groundTrackChart() : ""}
      ${related ? `<h3>Related notebooks</h3>${related}` : ""}
      ${
        sensors.length
          ? `<h3>Selected instruments</h3>
        ${sensors
          .map((s) =>
            s.name
              ? `<details class="sensor">
          <summary><b>${esc(s.code)}</b><span>${esc(s.description)}</span>${icon(
            "chevron-down",
            14,
          )}</summary>
          <p>${esc(s.name)}</p></details>`
              : `<p>${esc(s.code)}</p>`,
          )
          .join("")}`
          : ""
      }
      <p class="note">NORAD ${esc(sat.id)}${
        elements?.OBJECT_ID ? " · " + esc(elements.OBJECT_ID) : ""
      }
        <br>SGP4 estimate${sat.epoch ? " · Epoch " + dateLabel(sat.epoch) + " UTC" : ""}</p>`;
  }
  function updateOrbit([lon, lat, alt]) {
    const altitude = $("#altitude");
    if (!altitude) return;
    const location = $("#coordinates");
    const km = number(Math.round(alt)) + " km";
    const where = coordinates(lat, lon);
    if (altitude.textContent !== km) altitude.textContent = km;
    if (location.textContent !== where) location.textContent = where;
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
    if (replay) {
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
    if (typeof id === "string" && id.startsWith("sample:")) {
      setPlay(false);
      const { layer, row } = replay.sample(id);
      const instant = new Date(row.time).toISOString().replace("T", " ").replace("Z", " UTC");
      showDialog(
        layer.title,
        `<h3>${esc(layer.source.variable)}</h3>
        <div class="metric" style="color:${layer.color}">${number(row.value)} <small>${esc(
          layer.source.unit,
        )}</small></div>
        <p>${esc(row.label)}<br>${instant}<br>${coordinates(row.lat, row.lon)}</p>
        <p>${esc(layer.source.agency)} · ${esc(layer.source.description)}</p>
        ${eventMetadata(row)}
        ${["fire", "earthquake"].includes(layer.key) ? nearbyReplay(row) : ""}
        ${
          studies?.[layer.key]
            ? link(
                layer.key,
                "Open " + esc(layer.title) + " notebook " + icon("arrow-right", 15),
                "study-link",
              )
            : ""
        }`,
      );
      return;
    }
    const sat = sats.find((s) => s.id === id);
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
      [lon, lat] = orbitPosition(sat, frame);
      title = sat.name;
      html = missionDetails(sat);
    } else {
      const [g, i] = String(id).split(":");
      const rec = study ? rows[+id] : ground[g].records[i];
      if (study && rec.time) {
        reading = rec;
        now = false;
        highlight?.(reading);
      }
      title = study ? model.title : ground[g].name;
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
           study
             ? atTime + compareLayers(rec.time, "Compare layers at this time")
             : link(ground[g].study, "Open notebook " + icon("arrow-right", 16), "study-link")
         }`;
    }
    if (story) {
      if (focus && lat != null) (flat ? map : globe).setView(lat, lon);
      render();
      showDialog(title, html);
      return;
    }
    togglePanel(true);
    panel.scrollTop = 0;
    panel.innerHTML = `<div class="detail${sat ? " mission" : ""}">${
      sat ? btn("hide-mission", "Hide mission details", "panel-left-close") : ""
    }<button id="back">${icon("arrow-left", 16)} ${
      overview ? "Data sources" : "All observations"
    }</button>
      <h2>${esc(title)}</h2>${html}</div>`;
    panel.onclick = null;
    $("#back").onclick = () => {
      if (sat && !flat && globe?.track) {
        returnToEarth();
        return;
      }
      selected = null;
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
    if (sat) $("#hide-mission").onclick = () => togglePanel(false);
    if (sat && !flat && globe.track) follow(sat, orbit);
    else if (focus && lat != null) (flat ? map : globe).setView(lat, lon);
    render();
  }
  function studyPanel() {
    const peak = rows.findIndex((r) => r.value === max);
    $("#panel").innerHTML = studySummary(model, { legend, min, max, peak, compareLayers });
    refreshChart?.();
    $("#peak").onclick = () => select(peak, true);
    $("#collapse").onclick = () => togglePanel(false);
    $("#threshold").value = filter;
    $("#threshold").oninput = (e) => {
      filter = Math.min(max, +e.target.value);
      if (reading && reading.value < filter) {
        now = true;
        reading = undefined;
      }
      render();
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
    .filter((r) => r.lat != null)
    .map((r, id) => ({
      id,
      lat: r.lat,
      lon: r.lon,
      color: study ? ramp[intensity(r.value)] : color,
      value: r.value,
      radius: 1.8 + 3.3 * Math.sqrt((r.value - min) / (max - min || 1)),
      label: r.label + " · " + number(r.value) + " " + source.unit,
    }));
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
      $("#timeline").hidden = current;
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
  function render() {
    if ((flat && !map) || (!flat && !globe)) return;
    const time = now ? Date.now() : timed ? start + frame * step : reading.time;
    if (timed && !now) {
      const t = $("#time");
      t.value = frame;
      t.style.setProperty("--progress", (100 * frame) / end + "%");
      const date = new Date(time);
      $("#clock").innerHTML = `<span>${dateLabel(
        time,
        "date",
      )}, ${date.getUTCFullYear()}</span> ${date.toISOString().slice(11, 19)}`;
      t.setAttribute("aria-valuetext", date.toISOString());
    }
    let ctx;
    if (!flat) {
      globe.paint?.(time, timed && now);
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
        hits = [];
        updateOrbit(orbitPosition(globe.following, frame));
        return;
      }
      ctx = globe.paths.getContext("2d");
      ctx.clearRect(0, 0, globe.paths.width, globe.paths.height);
      if (timed && now) {
        hits = [];
        return;
      }
    }
    const points = measurementPoints.filter(
      (p) => p.value >= filter && (!storyGroup || storyGroup.has(p.id)),
    );
    // At geosynchronous scale even a few screen-sized markers cover Earth.
    // Keep the layer selections intact for the return to the overview.
    if (!orbitFocus) {
      for (const j of enabledGround) points.push(...sites[j]);
      replay?.append(points, time);
    }
    const lines = [];
    if (!flat) drawPoints(ctx, points);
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
        const shift = clamp(x, 52, root.clientWidth - 52) - x;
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
    if (flat) map.draw(points, lines);
  }

  function layout() {
    const { clientWidth: w, clientHeight: h } = $("#scene");
    const panelOpen = replay && !now && !$("#panel").hidden && w > 800;
    if (globe?.following) {
      // Keep the subject centered in the sky left visible by the mission panel.
      const left = panelOpen ? $("#panel").offsetLeft + $("#panel").offsetWidth : 0;
      const spare = Math.max(0, w - left - 0.93 * h);
      const shift = globe.following.positions[0][2] > 30000 ? Math.min(spare / 3, h * 0.08) : 0;
      return { x: (w + left) / 2 + shift, y: h * 0.49, r: h * 0.385 };
    }
    if ((trueScale || orbitFocus) && !now) {
      const left = panelOpen ? $("#panel").offsetLeft + $("#panel").offsetWidth : 0;
      const width = w - left;
      const altitude = apogees.get(orbitFocus) ?? maxAltitude;
      const stackedControls = orbitFocus && w <= 800;
      const availableRadius = Math.min(width / 2 - 48, h / 2 - (stackedControls ? 88 : 42));
      return {
        x: left + width / 2,
        y: h * (stackedControls ? 0.47 : 0.51),
        r: Math.max(10, availableRadius / scaleHeight(altitude)),
      };
    }
    const offset = panelOpen ? Math.min(w * 0.095, 133) : 0;
    return {
      x: w / 2 + offset,
      y: h * 0.49,
      r: Math.min(w * (offset ? 0.237 : 0.311), h * (orbits ? 0.385 : 0.425)),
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
    if (flat && !map) {
      map = createTiles($("#tiles"), {
        lat: center[0],
        lon: center[1],
        zoom: kind === "lightning" ? 3 : 2,
        texture: textures.day,
        onSelect: (id) => select(id),
      });
    } else if (!flat && !globe) {
      const el = $("#space");
      const factory = system
        ? createSolarSystem
        : !solar && typeof createSpaceView === "function"
        ? createSpaceView
        : createGlobe;
      globe = factory(el, {
        solar,
        center,
        layout,
        change: render,
        sats,
        visibleSatellite,
        position: (s) => orbitPosition(s, frame),
        scaleHeight,
        onTerrainView: terrain?.update,
      });
      if (system) {
        if (globe.setMode) {
          for (const b of document.querySelectorAll("[data-body]"))
            b.onclick = () => switchSolar(b.dataset.body);
          $("#sun-now").onclick = () => useClock(true);
          switchSolar(sceneMode);
        } else {
          $(".modes").hidden = $("#solar-readout").hidden = $(".globe-options").hidden = true;
          $(".caption").textContent = "2012 composite · Sun + Earth requires WebGL 2";
        }
      }
      // Applying a stored cloud preference immediately repaints the scene.
      // Mount the spacecraft markers before that first render.
      if (!solar) $(".markers").innerHTML = sats.map(satelliteMarkup).join("");
      if (!clouds && (!solar || globe.setMode)) globe.clouds(false);
      if (solar) return globe.update();
      for (const s of sats) document.getElementById("craft-" + s.id).onclick = () => select(s.id);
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
        return match;
      };
      let press;
      el.addEventListener("pointerdown", (e) => {
        press = [e.clientX, e.clientY];
      });
      el.addEventListener("pointermove", (e) => {
        if (press && Math.hypot(e.clientX - press[0], e.clientY - press[1]) > 5) press = null;
        const p = nearest(e),
          out = $("#tip");
        out.hidden = !p || !!e.buttons;
        if (!out.hidden) {
          out.textContent = p.label;
          out.style.top = e.clientY + 12 + "px";
          out.style.left = clamp(e.clientX + 12, 5, root.clientWidth - out.offsetWidth - 5) + "px";
        }
      });
      el.addEventListener("pointerleave", () => {
        $("#tip").hidden = true;
      });
      el.addEventListener("click", (e) => {
        if (!press || e.target.closest("button")) return;
        const p = nearest(e);
        if (p) select(p.id);
      });
    }
    if (!solar) terrain?.bind(globe, !flat);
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
    $("#info").onclick = about;
    if (!studies) return;
    if (plots) {
      root.insertAdjacentHTML("beforeend", plots);
      $("#more-plots").onclick = () =>
        root.lastElementChild.scrollIntoView({ block: "start", behavior: "smooth" });
    }
    if ($("#products"))
      $("#products").onclick = () =>
        showProducts(model, activeStormProduct(), { showDialog, link });
    closeNotebooks = bindNotebookPicker($("#notebook-nav"));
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
    root.classList.toggle("composite", !!replay);
    root.classList.toggle("science", study || storm);
    root.classList.toggle("storm", storm);
    root.classList.toggle("story", story);
    root.classList.toggle("solar-disk", disk);
    root.scrollTop = 0;
    root.classList.toggle("volcanology", volcano);
    root.classList.remove("true-scale", "present");
    root.classList.toggle("solar-system", system);
    const top =
      (studies ? header() : "") +
      (!volcano && (study || storm) ? scienceHeading(model, storm, link, story, disk) : "");
    if (disk) {
      root.innerHTML = top + solarDiskLayout(model.solarEvents) + "<dialog></dialog>";
      bindToolbar();
      disposePlayer = mountSolarDisk(model.solarEvents, { query, showDialog, playback: model.solarPlayback });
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
      root.innerHTML = top + stormLayout(sources) + "<dialog></dialog>";
      bindToolbar();
      disposePlayer = mountStorm(sources, { showDialog, coordinates, query });
      return;
    }
    const scene = `
      <div id="scene">
        <div id="space"></div><div id="tiles" hidden></div>
        ${replay ? '<aside class="panel" id="panel"></aside>' : ""}
        ${
          (study && !story) || replay
            ? btn("open", study ? "Show observations" : "Show data sources", "layers", "panel")
            : ""
        }
        <div class="globe-options">
        ${
          lighting
            ? `<button id="sunlight" class="panel" title="Daylight, current time and location">${icon(
                "sun",
                15,
              )}Sunlight</button>`
            : ""
        }
        ${
          solar && !system
            ? ""
            : `<button id="clouds" class="panel" role="switch" aria-checked="${clouds}">${icon(
                "cloud",
                15,
              )}Clouds<b></b></button>`
        }
        ${
          orbits
            ? '<button id="height-mode" class="panel" role="switch" aria-label="True altitude scale" aria-checked="false" title="Show orbital distances at the same scale as Earth">True scale<b></b></button>'
            : ""
        }</div>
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
        ${
          replay
            ? `<button id="compact-layers" aria-label="Open active layers" class="panel" hidden></button>`
            : ""
        }
        ${
          solar
            ? ""
            : `<div class="panel modes"><button id="toGlobe">${icon(
                "globe",
                16,
              )}3D Globe</button><button id="toTiles">${icon("map", 16)}2D Map</button></div>`
        }
        ${
          system
            ? `<div class="panel modes"><button data-body="pair">Sun + Earth</button><button data-body="sun">Sun</button><button data-body="earth">Earth</button></div>
        <div id="solar-readout"><div id="sun-distance"></div><strong id="sun-moment"></strong> <button id="sun-now" hidden>Now</button></div>`
            : ""
        }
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
        ${studies ? "" : btn("info", "About this visualization", "info", "panel")}
        <output id="tip" hidden></output>
      </div>`;
    const content = story
      ? storyLayout(model, scene)
      : study
      ? `<div class="dashboard-core">${scene}<aside id="panel" class="panel"></aside></div>${studyCharts(
          source,
        )}`
      : scene;
    root.innerHTML = `${top}${content}
      ${
        timed
          ? timeline() +
            '<section id="present" class="panel" hidden><strong>Now</strong><span id="present-stamp"></span><small>Archived layers paused</small><button id="archive">Return to replay</button></section>'
          : ""
      }
      <dialog></dialog>`;
    bindToolbar();
    if (orbits) {
      $("#return-earth").onclick = returnToEarth;
      $("#orbit-view").onclick = () => follow(orbitFocus || globe.following, !orbitFocus);
      $("#previous-sat").onclick = () => hop(-1);
      $("#next-sat").onclick = () => hop(1);
      if (replay && studies) $("#craft-name").onclick = () => togglePanel($("#panel").hidden);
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
    if (!story && (studies || replay)) {
      $("#open").onclick = () => togglePanel(true);
      if (replay)
        $("#compact-layers").onclick = () => {
          tab = "layers";
          selected = null;
          groupList();
          togglePanel(true);
          render();
        };
      if (replay) groupList();
      else studyPanel();
      wide = matchMedia("(min-width:801px)");
      togglePanel(wide.matches);
      wide.onchange = () => togglePanel(wide.matches);
    }
    $("#plus").onclick = () => (flat ? map : globe).zoomBy(1);
    $("#minus").onclick = () => (flat ? map : globe).zoomBy(-1);
    $("#reset").onclick = () => {
      const sat = sats.find((s) => s.id === selected);
      if (orbitFocus) aimAtOrbit(orbitFocus);
      else if (sat && (flat || !globe?.track)) {
        const [lon, lat] = orbitPosition(sat, frame);
        (flat ? map : globe).setView(lat, lon);
      } else (flat ? map : globe).reset();
    };
    if (lighting) {
      daylight = createDaylight({ timed, change: render, useClock, focus: focusLocation });
      daylightTimer = setInterval(() => {
        if (now && !flat && !document.hidden) render();
      }, 10000);
    }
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
      $("#toGlobe").onclick = () => switchMode(false);
      $("#toTiles").onclick = () => switchMode(true);
    }
    if (timed) {
      $("#archive").onclick = () => useClock(false);
      $("#time").oninput = (e) => scrub(+e.target.value);
      $("#play").onclick = () => setPlay(!playing);
      $("#rewind").onclick = () => scrub(frame - 3600000 / step);
      $("#forward").onclick = () => scrub(frame + 3600000 / step);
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
    switchMode(flat);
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
      const platform = sats.find((s) => s.name === target || s.id === target || s.aliases?.includes(target));
      const t = (Number(query.get("t")) - start) / step;
      if (t >= 0 && t <= end) {
        frame = t;
        render();
      }
      if (platform) select(platform.id, true, view === "orbit");
      if (query.get("play") === "1") setPlay(true);
    }
  }
  setup();
  return () => {
    closeNotebooks?.();
    playing = false;
    cancelAnimationFrame(animation);
    clearInterval(daylightTimer);
    daylight?.destroy();
    disposePlayer?.();
    if (wide) wide.onchange = null;
    map?.destroy();
    globe?.destroy();
  };
}

if (pages) {
  let unmount;
  function navigate() {
    unmount?.();
    const key = location.hash.slice(1).split("?")[0];
    const page = pages[Object.hasOwn(pages, key) ? key : initial];
    document.title = "Orbital · " + (page.title || "Overview");
    unmount = mountAtlas(page);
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
  controls.onload = () => mountAtlas(initial);
  document.head.append(styles, controls);
} else mountAtlas(initial);
