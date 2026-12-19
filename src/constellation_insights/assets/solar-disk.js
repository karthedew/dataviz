// Equator-on orthographic schematic in solar north-up coordinates. Locations are
// as reported for individual events. Do not rotate them to the end of the week.
function solarDiskPoint({ lat, lon }) {
  if (!Number.isFinite(lat) || !Number.isFinite(lon) || Math.abs(lat) > 90 || Math.abs(lon) > 90)
    return null;
  const phi = lat * Math.PI / 180;
  return { x: 50 + 50 * Math.cos(phi) * Math.sin(lon * Math.PI / 180), y: 50 - 50 * Math.sin(phi) };
}

function solarRegionFor(event, regions) {
  if (!event.region || !event.region_time) return null;
  return regions.find((r) =>
    r.id === event.region && Date.parse(r.time) === Date.parse(event.region_time)
  ) || null;
}

function solarFlareStrength(event) {
  const match = /^([ABCMX])(\d+(?:\.\d+)?)$/.exec(event.class);
  return match ? Number(match[2]) * 10 ** "ABCMX".indexOf(match[1]) : 0;
}

// The catalog is sorted newest first. Even unlocated flares are observations.
function solarDiskInitial(events, target) {
  return (target && events.find(e => e.id === target)) || events[0] || null;
}

function solarDiskGrid() {
  // Meridians are half ellipses. The disk itself is an illustration, not an image.
  const arcs = [-60, -30, 30, 60].map((angle) => {
    const radius = Math.sin(angle * Math.PI / 180) * 100;
    return `<path d="M0 -100 A${Math.abs(radius)} 100 0 0 ${angle > 0 ? 1 : 0} 0 100 M-100 ${radius} H100"/>`;
  });
  return `<svg class="sd-graticule" viewBox="-100 -100 200 200" aria-hidden="true">
    <defs>
      <filter id="sd-grain" x="0" y="0" width="100%" height="100%">
        <feTurbulence type="fractalNoise" baseFrequency="1.3" numOctaves="3" seed="17" />
        <feColorMatrix type="saturate" values="0"/>
      </filter>
    </defs>
    <rect x="-100" y="-100" width="200" height="200" opacity=".43" filter="url(#sd-grain)"/>
    <g stroke="#472107" fill="none" opacity=".40" stroke-width=".38">
      <path d="M-100 0H100 M0 -100V100"/>
      <g stroke-dasharray="1.4 1.8">${arcs.join("")}</g>
    </g>
  </svg>`;
}

function solarDate(iso, short = false) {
  return iso ? dateLabel(Date.parse(iso), short ? "date" : undefined) : "—";
}

function solarForecast(forecast) {
  if (!forecast?.days?.length) return "<p>No published forecast for this snapshot.</p>";
  const dayHeaders = forecast.days.map((d) => `<th scope="col">${solarDate(d.date, true)}</th>`);
  const variables = [
    ["c", "C-class flare"], ["m", "M-class flare"], ["x", "X-class flare"],
    ["proton", "Proton event"], ["kp", "Max 3 h Kp"],
  ];
  const rows = variables.filter(([key]) => forecast.days.some((d) => Number.isFinite(d[key])))
    .map(([key, title]) => `<tr><th scope="row">${title}</th>${forecast.days.map((d) => {
      const value = d[key];
      if (!Number.isFinite(value)) return "<td>—</td>";
      return `<td>${number(value)}${key === "kp" ? "" : "%"}</td>`;
    }).join("")}</tr>`);
  return `<table aria-label="NOAA daily space weather forecast">
    <thead><tr><th scope="col">UTC</th>${dayHeaders.join("")}</tr></thead>
    <tbody>${rows.join("")}</tbody>
  </table>
  <small>Probabilities issued ${solarDate(forecast.issued)} UTC</small>
  ${forecast.kp_issued ? `<small>Kp issued ${solarDate(forecast.kp_issued)} UTC</small>` : ""}`;
}

function solarDiskLayout(data, kp) {
  // Show quiet days too, including both partial days of a rolling week.
  const days = [];
  const first = Date.parse(data.start?.slice(0, 10));
  for (let ms = first; ms < Date.parse(data.end); ms += 86400000)
    days.unshift(new Date(ms).toISOString().slice(0, 10));
  const fallback = kp ? "" : `<section class="panel sd-forecast">
    <div class="sd-top"><h2>NOAA forecast · 3 days</h2><button id="sd-sources">Sources ${icon("arrow-up-right", 13)}</button></div>
    ${solarForecast(data.forecast)}
  </section>`;
  return `${fallback}<div class="sd-body">
    <section class="panel sd-map">
      <div class="sd-top">
        <h2 id="sd-title">Flare locations</h2>
        <button id="sd-catalog" hidden>${icon("grid-2x2", 14)} All flares</button>
        <select aria-label="Flare date in UTC" id="sd-day">
          <option value="">Full range</option>
          ${days.map((day) => `<option value="${esc(day)}">${solarDate(day, true)} UTC</option>`).join("")}
        </select>
      </div>
      <div class="sd-space">
        <div class="sd-sun">
          <canvas id="sd-surface" aria-hidden="true"></canvas>
          ${solarDiskGrid()}
          <span class="sd-n">N</span><span class="sd-s">S</span>
          <span class="sd-e">E</span><span class="sd-w">W</span>
          <div id="sd-motion" role="group" aria-label="Active regions and recent flares" hidden></div>
          <div id="sd-pins" role="group" aria-label="Select a solar flare"></div>
          <div id="sd-pin-label" hidden></div>
        </div>
      </div>
      <div class="sd-legend">
        <span id="sd-region-key" hidden><i></i>Region</span>
        <span><i></i>Flare position</span>
        <span><i class="sd-proxy"></i>Region center</span>
        <button id="sd-method">Map guide ${icon("info", 14)}</button>
      </div>
      <div class="sd-foot" id="sd-coverage"></div>
      ${typeof solarReplayLayout === "function" ? solarReplayLayout() : ""}
    </section>
    <aside class="panel sd-detail" aria-live="polite" aria-label="Selected flare and sunspot group"></aside>
    <section class="panel sd-list">
      <div class="sd-top"><h2>Flares <span id="sd-total"></span></h2>
        <select id="sd-filter" aria-label="Filter flare locations">
          <option value="all">All events</option>
          <option value="mapped">On disk</option>
          <option value="event">Flare positions</option>
          <option value="region">Region centers</option>
        </select>
      </div>
      <div class="sd-columns"><span>Class</span><span>Peak · UTC</span><span>Region</span></div>
      <div id="sd-events" aria-label="Flare catalog"></div>
    </section>
  </div>`;
}

function solarSpotFields(region) {
  const field = (name, value) => `<div><dt>${name}</dt><dd>${esc(value ?? "—")}</dd></div>`;
  return `<dl>
    ${field("Sunspots", region.spots)}
    ${field("Spot area", region.area == null ? null : number(region.area) + " µHem")}
    ${field("Magnetic class", region.magnetic)}
    ${field("Spot class", region.classification)}
  </dl>`;
}

function solarDiskDetails(event, region) {
  if (!event) return "<p>No events match this selection.</p>";
  const field = (name, value) => `<div><dt>${name}</dt><dd>${esc(value ?? "—")}</dd></div>`;
  const type = { event: "Flare position", optical: "Optical flare", region: "Region center" };
  const source = type[event.position_source] || "Position";
  const duration = event.end && Date.parse(event.end) - Date.parse(event.start);
  const location = event.location ? event.location + (solarDiskPoint(event) ? "" : " · off disk") : "Unlocated";
  return `<div class="sd-top">
      <h2><b>${esc(event.class)}</b> flare</h2>
      <span>Peak · ${solarDate(event.peak)} UTC</span>
    </div>
    <dl>
      ${field(source, location)}
      ${field("Duration", Number.isFinite(duration) ? number(duration / 60000) + " min" : null)}
    </dl>
    <div class="sd-region">
      <h3>${event.region ? "NOAA region " + esc(event.region) : "No region assigned"}</h3>
      ${region ? `<small>Sunspot report · ${solarDate(region.time, true)} UTC</small>
        ${solarSpotFields(region)}`
        : `<p>${!event.location ? "X-rays were detected, but there is no reliable position to plot on the Sun." : event.region ? "No matching sunspot report for this flare." : "This event has no reported link to a sunspot group."}</p>`}
    </div>`;
}

// Keep all events with coincident positions available. Deliberately do not
// jitter their coordinates or infer unreported locations from neighboring days.
function solarDiskGroups(events) {
  const groups = new Map();
  for (const e of events) {
    const point = solarDiskPoint(e);
    if (!point) continue;
    const key = [e.lat, e.lon].join("/");
    if (!groups.has(key)) groups.set(key, { ...point, events: [] });
    groups.get(key).events.push(e);
  }
  return [...groups.values()];
}

function filterFlares(events, day, locations = "all") {
  return events.filter(e => {
    if (day && !e.peak.startsWith(day)) return false;
    if (!locations || locations === "all") return true;
    if (!solarDiskPoint(e)) return false;
    if (locations === "mapped") return true;
    return locations === "region" ? e.position_source === "region" : e.position_source !== "region";
  });
}

function mountSolarDisk(data, { query, showDialog, playback }) {
  const events = [...data.events].sort((a, b) => Date.parse(b.peak) - Date.parse(a.peak));
  const list = $("#sd-events");
  const pins = $("#sd-pins");
  const label = $("#sd-pin-label");
  const selection = $(".sd-detail");
  const filter = $("#sd-filter");
  const day = $("#sd-day");
  let groups, rows, current, player;

  function select(event, reveal = true) {
    current = event;
    setAnalysisParameter("flare", event?.id);
    selection.innerHTML = solarDiskDetails(event, event && solarRegionFor(event, data.regions));
    for (const [i, button] of [...list.querySelectorAll("button")].entries()) {
      const selected = event === rows[i];
      button.setAttribute("aria-pressed", selected);
      if (reveal && selected) list.scrollTop = button.offsetTop - (list.clientHeight - button.offsetHeight) / 2;
    }
    label.hidden = true;
    if (player?.active) return;
    for (const [i, button] of [...pins.querySelectorAll("button")].entries()) {
      const group = groups[i];
      const selected = group.events.includes(event);
      button.setAttribute("aria-pressed", selected);
      if (!selected) continue;
      label.hidden = false;
      label.style.left = Math.min(86, Math.max(14, group.x)) + "%";
      label.style.top = group.y + "%";
      label.classList.toggle("sd-label-below", group.y < 20);
      const index = group.events.indexOf(event) + 1;
      const count = group.events.length;
      label.textContent = event.class + (event.region ? " · AR " + event.region : "")
        + (count > 1 ? ` · ${index}/${count}` : "");
      button.classList.toggle("sd-proxy", event.position_source === "region");
    }
  }

  function refresh(target) {
    rows = filterFlares(events, day.value, filter.value);
    setAnalysisParameter("day", day.value || null);
    setAnalysisParameter("locations", filter.value === "all" ? null : filter.value);
    groups = solarDiskGroups(rows);
    $("#sd-total").textContent = rows.length;
    const mapped = groups.reduce((n, g) => n + g.events.length, 0);
    const unlocated = rows.filter(e => !e.location).length;
    $("#sd-coverage").textContent = `${mapped} of ${rows.length} on disk · ${unlocated ? `${unlocated} unlocated · ` : ""}Positions at observation time · Schematic`;
    list.innerHTML = rows.map((e, i) => `<button data-event="${i}">
      <b>${esc(e.class)}</b><span>${solarDate(e.peak)}</span><small>${esc(e.region || "—")}</small>
    </button>`).join("") || "<p>No matching flares</p>";
    pins.innerHTML = groups.map(({ x, y, events }, i) => {
      const e = events[0];
      const proxy = events.every((r) => r.position_source === "region");
      const location = (proxy ? "Region center " : "") + e.location;
      const tooltip = events.length > 1
        ? `${location} · ${events.length} flares · Select to cycle`
        : `${e.class} flare · ${solarDate(e.peak)} UTC · ${location}`;
      return `<button data-site="${i}" class="sd-pin${proxy ? " sd-proxy" : ""}"
        title="${esc(tooltip)}" aria-label="${esc(tooltip)}" style="left:${x}%;top:${y}%"><i></i></button>`;
    }).join("");
    if (!player?.active) select(solarDiskInitial(rows, target));
    player?.load(rows, day.value);
  }
  function rememberSelection() {
    if (pages) return;
    const params = new URLSearchParams(location.search);
    if (current) params.set("flare", current.id);
    else params.delete("flare");
    if (day.value) params.set("day", day.value);
    else params.delete("day");
    if (filter.value !== "all") params.set("locations", filter.value);
    else params.delete("locations");
    player?.writeParams(params);
    history.replaceState(history.state, "", "?" + params);
  }
  pins.onclick = (e) => {
    const button = e.target.closest("button[data-site]");
    if (!button) return;
    let site = groups[Number(button.dataset.site)];
    // Neighboring hit targets can overlap near the limb. Prefer the closest
    // marker for a pointer click; a keyboard activation keeps its focused site.
    if (e.detail) {
      const box = $(".sd-sun").getBoundingClientRect();
      const x = 100 * (e.clientX - box.left) / box.width;
      const y = 100 * (e.clientY - box.top) / box.height;
      const distance = g => Math.hypot(g.x - x, g.y - y);
      for (const g of groups) if (distance(g) < distance(site)) site = g;
    }
    const group = site.events;
    select(group[(group.indexOf(current) + 1) % group.length]);
    rememberSelection();
  };
  list.onclick = (e) => {
    const button = e.target.closest("button[data-event]");
    if (!button) return;
    const event = rows[Number(button.dataset.event)];
    if (player?.active) player.jump(event);
    else select(event, false);
    rememberSelection();
  };
  day.onchange = filter.onchange = () => {
    refresh(current?.id);
    rememberSelection();
  };
  $("#sd-method").onclick = () => showDialog("Reading the solar disk", `
    <p>Solar north is up and west is to the right. The grid shows 30° steps on an equator-on projection. The disk is schematic. Each position belongs to its own observation time.</p>
    <p>Solid dots mark reported flare coordinates, including optical counterparts. Rings show the daily center of a linked active region when flare coordinates are unavailable. These centers are approximate.</p>
    <p>Select a shared marker again to cycle through events at that position. The list also includes unlocated flares and events beyond the limb.</p>
    <p>Replay moves active-region centers between consecutive daily NOAA reports. At either end it estimates up to 24 hours of rotation using the region’s latitude. Dark marks show groups with reported spots. Outlines indicate missing or zero spot counts. The surface texture and marker sizes are illustrative.</p>
    <p>Flares pulse at the X-ray peak. Rings follow the estimated center at replay time. A pulse at the limb stays visible briefly as the source rotates out of view. The tail is a display setting independent of the reported flare duration. Click a row to jump to its peak.</p>
    <p>Sunspot area is measured in millionths of a solar hemisphere (µHem). The report date can differ from the flare peak.</p>`);
  $("#sd-sources").onclick = () => showDialog("Solar observations and forecast", `
    <p>${esc(data.description)}</p>
    <p>Measured Kp covers completed three-hour intervals. The three-day forecast gives Kp every three hours. The outlook and the seven cards show daily maxima.</p>
    <p><a href="https://www.swpc.noaa.gov/noaa-scales-explanation" target="_blank" rel="noopener noreferrer">NOAA geomagnetic storm scale ${icon("arrow-up-right",14)}</a></p>
    ${data.sources.filter((s) => s.url.startsWith("https://")).map((s) =>
      `<p><a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${esc(s.name)} ${icon("arrow-up-right",14)}</a></p>`
    ).join("")}`);
  if (data.start && data.end) {
    player = mountSolarReplay(data, {
      select, rememberSelection, playback,
      showCatalog: () => refresh(current?.id),
    });
  }
  for (const [picker, key] of [[day, "day"], [filter, "locations"]]) {
    const value = query.get(key);
    if (value && [...picker.options].some((o) => o.value === value)) picker.value = value;
  }
  refresh(query.get("flare"));
  player?.open(query);
  return () => player?.destroy();
}
