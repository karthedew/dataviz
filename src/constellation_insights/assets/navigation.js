// Shared notebook directory and camera controls. Native links also work in
// exported HTML, where the top-level router follows hash changes.
function insightsHeader(model, { link, plots, camera, view, bodies }) {
  const { application, kind, analysisUrl } = model;
  const studies = application?.pages ?? model.studies;
  const analysis = analysisUrl && kind === "overview" ? analysisLink(model) : null;
  const categories = [...new Set(Object.values(studies).map((s) => s.category || "Other"))];
  const canonicalView = view === "presentation" ? "briefing" : view;
  const browse = ["briefing", "bulletin"].includes(canonicalView) ? canonicalView : "observations";
  const cards = Object.entries(studies).map(([key, s]) => {
    const destination = link(
      key,
      `<span class="notebook-icon" style="--topic:${esc(s.color)}">${icon(s.icon, 19)}</span>
       <span><strong>${esc(s.title)}</strong><small>${esc(s.description || s.category || "")}</small></span>
       ${key === kind ? icon("check", 15) : ""}`,
      key === kind ? "active" : "", "?view=" + browse,
    );
    const keywords = [s.category, ...(s.instruments || []), ...(s.events || []).map(e => e.name)].join(" ");
    return destination.replace("<a ", `<a data-category="${esc(s.category || "Other")}" data-terms="${esc(keywords)}" `);
  }).join("");
  const brand = `<svg width="37" height="36" viewBox="0 0 40 40" fill="none" aria-hidden="true">
    <circle cx="20" cy="20" r="13" stroke="#deb984" stroke-width="1.5"/>
    <path d="M4 25 15 15 23 21 34 10M6 30Q22 31 34 10" stroke="#dfc08d" stroke-width="1.3"/>
    <g fill="#f1d4a6" stroke="#0a0e18" stroke-width="1.2">
      <circle cx="4" cy="25" r="2.8"/><circle cx="15" cy="15" r="2.5"/><circle cx="23" cy="21" r="2.5"/><circle cx="34" cy="10" r="3.3"/>
    </g></svg><span>${application && application.title !== "Constellation Insights" ? esc(application.title) : "Constellation <b>Insights</b>"}</span>`;
  return `<header>
    ${bodies ? btn("bodies-toggle", "Show bodies", "panel-left-open") : ""}
    ${link("", brand, "brand")}
    ${model.publication ? `<button id="week-status" type="button" title="${application ? "Notebook controls and time range" : "Time range, live refresh and data history"}" aria-haspopup="dialog"></button>` : ""}
    <button id="menu" hidden popovertarget="toolbar-items" aria-controls="toolbar-items">
      Menu ${icon("chevron-down",15)}
    </button>
    <div id="toolbar-items">
    <nav id="notebook-nav" aria-label="Notebooks">
      ${application ? application.shortcuts() : ""}
      ${analysis ? `<a class="open-lab" href="${esc(analysis)}" target="_blank" rel="noopener noreferrer">${icon("chart-line",16)}<span>Analysis</span></a>` : ""}
      <div class="notebook-switch">
        <button aria-expanded="false" aria-controls="notebook-picker" aria-label="Browse phenomenology notebooks">
          ${icon("grid-2x2", 16)}<span class="notebook-title">Phenomenologies</span>${icon("chevron-down", 14)}
        </button>
        <div id="notebook-picker" hidden>
          <div class="directory-head"><strong>Phenomenologies</strong><span>${Object.keys(studies).length} notebooks</span></div>
          <label>${icon("search", 16)}<input type="search" placeholder="${application ? "Search notebooks" : "Search notebooks, instruments and events"}"
              aria-label="Find a notebook" aria-controls="notebook-results" autocomplete="off"></label>
          <div id="categories" role="group" aria-label="Filter by subject">
            ${["", ...categories].map(c => `<button data-category="${esc(c)}" aria-pressed="${!c}">${esc(c || "All")}</button>`).join("")}
          </div>
          <div id="notebook-results">${cards}<div role="status"></div></div>
        </div>
      </div>
    </nav>
    <div class="actions">
      ${plots ? btn("more-plots", "Scroll to science plots", "chart-no-axes-column") : ""}
      ${model.products?.length ? productsButton() : ""}
      ${camera ? btn("clear-view", "Hide floating controls", "eye-off") : ""}
      ${btn("info", "About the data", "info")}${btn("fullscreen", "Toggle fullscreen", "maximize")}
    </div>
    </div>
  </header>`;
}

function analysisLink({analysisUrl, snapshot, period}) {
  let url = analysisUrl + "?snapshot=" + encodeURIComponent(snapshot);
  if (period) {
    url += "&from=" + encodeURIComponent(new Date(period.start).toISOString())
      + "&to=" + encodeURIComponent(new Date(period.end).toISOString());
  }
  return url;
}

function coverageNotice(period) {
  if (!period?.partial) return "";
  const spans = [];
  for (const {start, end} of period.coverage) {
    if (spans.at(-1)?.end === start) spans.at(-1).end = end;
    else spans.push({start, end});
  }
  return `<p class="period-notice">Partial coverage · Available UTC intervals: ${spans.map(p => `${dateLabel(p.start)} – ${dateLabel(p.end)}`).join("; ")}. Uncovered times have no published data.</p>`;
}

function bindWeeks(model, showDialog) {
  const button = $("#week-status");
  const { published, end, live } = model.publication;
  const following = !!(model.snapshotUrl || model.publication.following);
  const calendarIcon = `<svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round">
    <rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4m10-4v4M3 10h18M7 14h2m3 0h2m3 0h.1M7 17h2m3 0h2"/>
  </svg>`;
  const stamp = iso => new Date(iso).toISOString().slice(0, 16).replace("T", " ");
  function refresh() {
    const age = Date.now() - Date.parse(end);
    const current = live && age >= 0 && age < 2 * 3600000;
    const label = !following ? "Historic" : !live ? "Saved data" : current ? "Live" : "Delayed";
    const detail = model.period ? `${dateLabel(model.period.start)} – ${dateLabel(model.period.end)} UTC`
      : following && !current ? stamp(end) + " UTC"
      : dateLabel(end, following ? "time" : "date") + " UTC";
    const interval = model.snapshotUrl ? pollOptions.get(pollSeconds(location.search)) : null;
    const rate = interval ? `<span class="refresh-rate" aria-label="Refresh every ${interval}"> · ${interval.replace("seconds", "sec").replace(/minutes?/, "min")} Refresh</span>` : "";
    button.classList.toggle("fresh", following && current);
    const selection = model.application?.timeWindow || (model.application && model.period ? "Custom" : "");
    button.innerHTML = `${calendarIcon}${label}<span class="time-detail"> · ${detail}</span>${selection ? " · " + esc(selection) : rate}`;
  }
  refresh();
  button.refresh = refresh;
  button.onclick = async () => {
    if (model.application) {
      const source = live ? `<p>Published ${stamp(published)} UTC · Snapshot ${esc(model.snapshot)}</p>` : "";
      showDialog(model.period ? "Time range" : "Notebook controls",
        `<div class="week-info">${source}${coverageNotice(model.period)}${model.application.controls}</div>`);
      const picker = $("dialog .ci-time-picker");
      if (picker) bindTimeControl(picker);
      return;
    }
    showDialog("Time range & history", `<div class="week-info">
      <p>Published ${stamp(published)} UTC · ${live ? "Airflow publishes hourly. Individual feeds may end earlier." : "Saved sample data."}</p>
      <div id="week-choices">${model.analysisUrl ? "Loading available dates…" : "Use the notebook’s time controls to change the selected data. Static exports contain only the embedded selection."}</div></div>`);
    if (!model.analysisUrl) return;
    const host = $("#week-choices");
    try {
      const response = await fetch("/api/history", {cache:"no-store"});
      if (!response.ok) throw Error();
      const history = await response.json();
      if (!host.isConnected) return;
      const {weeks, sources = [], pinned} = history;
      // Old servers serve current assets but cache the HTML and ignore from/to.
      // Keep week selection usable until the server and page are both current.
      const ranges = history.latest && typeof timePicker === "function";
      const notice = !history.latest ? "Restart the dashboard server to enable custom dates."
        : "Reload the page to enable the calendar.";
      host.innerHTML = `<div id="time-picker">${!ranges ? notice : ""}</div>
        ${pinned ? "" : `<details ${ranges ? "" : "open"}><summary>Published seven-day replays</summary>
          <label>Ending (UTC) <select id="week-pick"><option value="">Latest publication</option>
          ${Object.entries(weeks).map(([cutoff,id]) => `<option value="${esc(id)}" ${!following && id === model.snapshot ? "selected" : ""}>${stamp(cutoff)}</option>`).join("")}
          </select></label><button id="week-open">Load week</button></details>`}
        ${sources.length ? `<details><summary>Latest collection · all feeds</summary><div class="scroll"><table><thead><tr><th>Source</th><th>Last success UTC</th><th>State</th><th>New / revised</th></tr></thead><tbody>
        ${sources.map(s => `<tr><td>${esc(s.source)}</td><td>${s.last ? stamp(s.last) : "—"}</td><td>${esc(s.state || "—")}</td><td>${number(s.added)} / ${number(s.revised)}</td></tr>`).join("")}</tbody></table></div></details>` : ""}
        ${model.kind === "soh" ? "" : `<a href="${esc(analysisLink(model))}&amp;study=${encodeURIComponent(model.kind === "overview" ? "weather" : model.kind)}#full-archive">Full archive in Analysis ↗</a>`}`;
      function open(params) {
        const url = new URL(location.href);
        const view = url.searchParams.get("view");
        url.search = "";
        if (view) url.searchParams.set("view", view);
        if (typeof pollSeconds === "function") {
          url.searchParams.set("poll", $("#live-poll")?.value || pollSeconds(location.search));
        }
        for (const [key, value] of Object.entries(params)) url.searchParams.set(key, value);
        location.assign(url);
      }
      if (!pinned) $("#week-open").onclick = () => {
        const snapshot = $("#week-pick").value;
        open(snapshot ? {snapshot} : {});
      };
      if (ranges) timePicker($("#time-picker"), model, history, open);
    } catch {
      host.textContent = "Could not load history. Reopen to retry.";
    }
  };
}

// Measure the actual one-line controls, including an optional update
// notification. A single DOM tree keeps the same handlers and focus order.
function bindHeader() {
  const header = $("#atlas > header");
  const menu = $("#menu");
  const actions = $("#toolbar-items");
  const closeDirectory = bindNotebookPicker($("#notebook-nav"));
  function layout() {
    const open = actions.matches(":popover-open");
    actions.removeAttribute("popover");
    menu.hidden = true;
    const available = header.getBoundingClientRect().right - parseFloat(getComputedStyle(header).paddingRight);
    if (actions.getBoundingClientRect().right > available + 0.5) {
      menu.hidden = false;
      actions.setAttribute("popover", "auto");
      if (open) actions.showPopover();
    }
  }
  actions.onbeforetoggle = e => {
    if (e.newState === "closed") closeDirectory();
    menu.setAttribute("aria-expanded", String(e.newState === "open"));
  };
  actions.addEventListener("click", e => {
    if (actions.matches(":popover-open") && e.target.closest(".actions button, a")) actions.hidePopover();
  });
  layout();
  const observer = new ResizeObserver(layout);
  observer.observe(header);
  observer.observe($(".brand"));
  if ($("#bodies-toggle")) observer.observe($("#bodies-toggle"));
  const updates = new MutationObserver(layout);
  updates.observe($(".actions"), { childList: true });
  return () => {
    observer.disconnect();
    updates.disconnect();
    closeDirectory();
  };
}

// A hover preview overlays the map. Only a pinned sidebar reserves a column.
function bindBodiesSidebar() {
  const workspace = $("#workspace");
  const panel = $("#panel");
  const toggle = $("#bodies-toggle");
  const craft = $("button#craft-name");
  const room = matchMedia("(min-width: 666px)");
  let pinned = false, preview = false, pending, timer;

  function cancel() {
    clearTimeout(timer);
    pending = undefined;
  }
  function sync() {
    cancel();
    toggle.hidden = root.matches(".unobstructed, .present");
    if (toggle.hidden) preview = false;
    const open = !toggle.hidden && (pinned || preview);
    if (!open && panel.contains(document.activeElement)) toggle.focus({ preventScroll: true });
    panel.inert = !open;
    root.classList.toggle("bodies-open", open);
    root.classList.toggle("bodies-pinned", open && pinned);
    toggle.title = pinned ? "Hide bodies" : preview ? "Keep bodies open" : "Show bodies";
    toggle.setAttribute("aria-label", toggle.title);
    toggle.setAttribute("aria-expanded", String(open));
    toggle.innerHTML = icon(pinned ? "panel-left-close" : "panel-left-open", 19);
    craft?.setAttribute("aria-expanded", String(open));
  }
  function pin(value) {
    pinned = value;
    preview = false;
    sync();
  }
  function schedule(show) {
    if (pinned || toggle.hidden || (pending ?? preview) === show) return;
    cancel();
    if (preview === show) return;
    pending = show;
    timer = setTimeout(() => {
      pending = undefined;
      if (show && (!room.matches || $("dialog[open], :popover-open"))) return;
      if (!show && panel.contains(document.activeElement)) return;
      preview = show;
      sync();
    }, show ? 160 : 240);
  }
  toggle.setAttribute("aria-controls", panel.id);
  toggle.onclick = () => pin(!pinned);
  if (craft) craft.onclick = () => pin(panel.inert);
  toggle.onpointerenter = e => {
    if (e.pointerType === "mouse" && !e.buttons) schedule(true);
  };
  toggle.onpointerleave = workspace.onpointerleave = () => schedule(false);
  // Listen on the workspace so the edge remains draggable on the globe and tiles.
  workspace.onpointermove = e => {
    if (pinned || e.pointerType !== "mouse" || e.buttons) return;
    schedule(e.clientX <= 10 || toggle.contains(e.target) || (preview && panel.contains(e.target)));
  };
  panel.onpointerenter = () => { if (preview) cancel(); };
  workspace.onpointerdown = () => { if (pending) cancel(); };
  panel.onfocusout = () => { if (preview && !panel.matches(":hover")) schedule(false); };
  function escape(e) {
    if (e.key !== "Escape" || panel.inert || $("dialog[open], :popover-open")) return;
    if (e.target.type === "search" && e.target.value) return;
    pin(false);
  }
  document.addEventListener("keydown", escape);
  function destroy() {
    cancel();
    document.removeEventListener("keydown", escape);
  }
  return { pin, sync, destroy };
}

function bindClearView(refresh) {
  const button = $("#clear-view");
  if (!button) return;
  function hide(value) {
    root.classList.toggle("unobstructed", value);
    button.title = value ? "Show floating controls" : "Hide floating controls";
    button.setAttribute("aria-label", button.title);
    button.setAttribute("aria-pressed", String(value));
    button.innerHTML = icon(value ? "eye" : "eye-off");
    for (const el of root.querySelectorAll("#scene :popover-open")) el.hidePopover();
    refresh();
  }
  button.onclick = () => hide(!root.classList.contains("unobstructed"));
  function restore(e) {
    if (e.key === "Escape" && root.classList.contains("unobstructed") && !$("dialog[open]")) hide(false);
  }
  document.addEventListener("keydown", restore);
  return () => document.removeEventListener("keydown", restore);
}

// All Earth views share the same popover. Each projection supplies only
// the settings it supports, keeping the original switches and replay state.
function mapSettings({ replay, lighting, clouds, orbits }) {
  const layers = replay?.layers.length > 0;
  return `<button class="panel" id="settings-toggle" popovertarget="map-settings"
      aria-controls="map-settings">${icon("settings-2",16)}Settings ${icon("chevron-down",14)}</button>
    <section class="panel" id="map-settings" popover="auto" aria-label="Map settings">
      <div id="settings-home">
        ${layers ? `<button id="toggle-layers" aria-controls="layer-picker">
          ${icon("layers",17)}Layers <span id="layer-count"></span>${icon("chevron-right",15)}</button>` : ""}
        ${lighting ? `<button id="sunlight" aria-controls="solar-location" title="Daylight, current time and location">
          ${icon("sun",17)}Sunlight ${icon("chevron-right",15)}</button>` : ""}
        <button id="clouds" role="switch" aria-checked="${clouds}">${icon("cloud",17)}Clouds<b></b></button>
        ${orbits ? `<button id="height-mode" role="switch" aria-checked="false"
          title="Show orbital distances at the same scale as Earth">${icon("orbit",17)}True scale<b></b></button>` : ""}
      </div>
      ${layers ? `<section id="layer-picker" aria-label="Phenomenology layers" hidden>
        ${settingsHeading("layers", "Layers")}${replay.controls()}</section>` : ""}
    </section>`;
}

function settingsHeading(key, title) {
  return `<div class="panel-heading">
    ${btn("back-" + key, "Back to settings", "arrow-left")}
    <h2>${title}</h2>${btn("close-" + key, "Close settings", "x")}</div>`;
}

function bindMapSettings(render) {
  const menu = $("#map-settings");
  if (!menu) return;
  const toggle = $("#settings-toggle");
  const home = $("#settings-home");
  function show(page) {
    home.hidden = !!page;
    for (const section of menu.children) {
      if (section !== home) section.hidden = section !== page;
    }
    menu.scrollTop = 0;
  }
  menu.onbeforetoggle = event => {
    const open = event.newState === "open";
    toggle.setAttribute("aria-expanded", String(open));
    if (!open) return;
    show(null);
    const box = toggle.getBoundingClientRect();
    menu.style.top = box.bottom + 7 + "px";
    menu.style.right = Math.max(8, innerWidth - box.right) + "px";
    menu.style.maxHeight = Math.max(90, innerHeight - box.bottom - 16) + "px";
  };
  function linkSettings(key, button, page) {
    if (!button) return;
    const back = $("#back-" + key);
    button.onclick = () => {
      show(page);
      render();
      back.focus({ preventScroll:true });
    };
    back.onclick = () => {
      show(null);
      button.focus({ preventScroll:true });
    };
    $("#close-" + key).onclick = () => menu.hidePopover();
  }
  linkSettings("layers", $("#toggle-layers"), $("#layer-picker"));
  linkSettings("light", $("#sunlight"), $("#solar-location"));
}

// Replay and layers remain independent of body selection and the map renderer.
function bindMapMenus(replay, render) {
  const time = $("#toggle-time");
  function timeline(open) {
    root.classList.toggle("time-open", open);
    $("#timeline").hidden = !open;
    time.setAttribute("aria-expanded", String(open));
    time.title = open ? "Hide replay controls" : "Show replay controls";
  }
  if (time) {
    time.onclick = () => timeline($("#timeline").hidden);
    $("#hide-time").onclick = () => timeline(false);
    timeline(false);
  }
  if (!replay?.layers.length) return;
  function count() {
    $("#layer-count").textContent = replay.layers.filter(l => l.visible && l.available !== false).length;
  }
  replay.bind(() => {
    count();
    render();
  });
  count();
}

// A register keeps the digits it was set with. Other readings need only a few.
function readingValue({ value, text, register }) {
  if (text) return esc(text);
  const size = Math.abs(value);
  if (size && (size < 1e-4 || size >= 1e7)) {
    const [digits, power] = value.toExponential(register ? 6 : 2).split("e");
    return `${Number(digits)} × 10<sup>${Number(power)}</sup>`;
  }
  const precision = register ? { maximumSignificantDigits: 7 }
    : size < 1 ? { maximumSignificantDigits: 3 } : { maximumFractionDigits: 2 };
  return value.toLocaleString("en-US", precision);
}

// Files write "W m-2 um-1" and call a plain number "1".
function readingUnit({ unit, text }) {
  if (text || !unit || unit === "1") return "";
  return " " + esc(unit).replace(/\bum\b/g, "µm").replace(/([a-z)])(-?\d+)/gi, "$1<sup>$2</sup>");
}

// "0.01 h" since the last file says little. Parts of an hour read better in minutes.
function readable(r) {
  return r.unit === "h" && Math.abs(r.value) < 1
    ? { ...r, value: Math.round(r.value * 60), unit: "min" } : r;
}

function operationalReadings(readings, title) {
  if (!readings?.length) return "";
  return `<div class="readback"><h3>${title}</h3>${readings.map(readable).map(r => `<div>
    <span>${esc(r.metric)}${r.register ? " · " + esc(r.register) : ""}</span>
    <strong>${readingValue(r)}${readingUnit(r)}</strong>
    <small>${dateLabel(r.time)} UTC</small></div>`).join("")}</div>`;
}

function informationUrl(value) {
  if (typeof value !== "string" || /[\s\\]/.test(value)) return "";
  try {
    const url = new URL(value);
    return url.protocol === "https:" && !url.username && !url.password ? url.href : "";
  } catch { return ""; }
}

// Instrument identity belongs in Bodies; operational readings live in SOH.
function instrumentList(sensors) {
  if (!sensors?.length) return "";
  return `<section class="body-instruments"><h3>Instruments</h3>${sensors.map(s => {
    const url = informationUrl(s.url);
    const name = esc(s.name || s.code || s.slug);
    const heading = s.code && s.code !== s.name ? `<b>${esc(s.code)}</b><span>${name}</span>` : `<span class="sensor-name">${name}</span>`;
    const attr = `class="sensor" data-instrument="${esc(s.slug || s.code || "")}"`;
    if (!s.description && !url) return `<div ${attr}><div class="sensor-heading">${heading}</div></div>`;
    return `<details ${attr}><summary>${heading}${icon("chevron-down", 14)}</summary>
      ${s.description ? `<p>${esc(s.description)}</p>` : ""}
      ${url ? `<a class="instrument-source" href="${esc(url)}" target="_blank" rel="noopener noreferrer">Instrument information ${icon("arrow-up-right", 14)}</a>` : ""}
      </details>`;
  }).join("")}</section>`;
}

function bodyHealthUrl(id, { embedded = false, query = new URLSearchParams(), period, snapshot } = {}) {
  const params = new URLSearchParams();
  if (embedded) params.set("body", id);
  else {
    if (query.has("poll")) params.set("poll", query.get("poll"));
    if (period) {
      params.set("from", new Date(period.start).toISOString());
      params.set("to", new Date(period.end).toISOString());
    } else if (query.has("snapshot")) params.set("snapshot", snapshot || query.get("snapshot"));
  }
  const target = embedded ? "#soh" : `/soh/${encodeURIComponent(id)}/`;
  return target + (params.size ? "?" + params : "");
}

function exportedNotebook(pages, initial, hash) {
  const [key, search] = hash.replace(/^#/, "").split("?");
  if (key !== "soh" || !pages.overview?.soh)
    return pages[Object.hasOwn(pages, key) ? key : initial];
  const bodyId = new URLSearchParams(search).get("body") || pages.soh?.bodyId;
  const body = pages.overview.soh.bodies.find(body => body.id === bodyId);
  return { ...pages.overview, kind: "soh", bodyId,
    title: (body?.name || "Body") + " · State of Health" };
}

function bodyDetails(body, { track = "", position = "", healthUrl, healthPage = "", studies = {}, link }) {
  const satellite = body.kind === "satellite";
  const url = informationUrl(body.url);
  const facts = body.untracked ? [["Altitude", "Not available"], ["Current position", "Not available"]] : satellite ? [
    ["Altitude", "—", "altitude"], ["Current position", "—", "coordinates"],
  ] : [["Elevation", Number.isFinite(body.altitude) ? number(body.altitude) + " km" : "Not available"],
    ["Fixed position", position]];
  const elements = body.elements;
  if (satellite) {
    const minutes = elements?.MEAN_MOTION > 0 ? 1440 / elements.MEAN_MOTION : null;
    facts.push(["Orbit period", minutes === null ? "Not available" : minutes >= 120
      ? Math.floor(Math.round(minutes) / 60) + " h " + Math.round(minutes) % 60 + " min"
      : minutes.toFixed(1) + " min"]);
    facts.push(["Inclination", Number.isFinite(elements?.INCLINATION) ? number(elements.INCLINATION) + "°" : "Not available"]);
  }
  const related = (body.related_notebooks ?? (body.phenomena || []).map(page => ({ page }))).map(destination => {
    const external = informationUrl(destination.url);
    if (external) return `<a class="study-link" href="${esc(external)}" target="_blank" rel="noopener noreferrer">${icon("file-text", 16)}${esc(destination.title || "Phenomenology")}${icon("arrow-up-right", 14)}</a>`;
    const { page, title, query } = destination;
    if (!Object.hasOwn(studies, page)) return "";
    return link(page, icon(studies[page].icon, 16) + esc(title || studies[page].title) + icon("arrow-right", 14),
      "study-link", query ? "?" + query : "");
  }).join("");
  return `<div class="mission-meta">${[body.agency, body.group].filter(Boolean).map(esc).join(" · ")}</div>
    ${body.description ? `<p class="mission-copy">${esc(body.description)}</p>` : ""}
    ${url ? `<a class="mission-source" href="${esc(url)}" target="_blank" rel="noopener noreferrer">${satellite ? "Mission" : "System"} information ${icon("arrow-up-right", 14)}</a>` : ""}
    ${satellite ? track || `<div class="track-unavailable"><h3>Ground track</h3><p>${body.untracked ? "Track unavailable. The published orbits don’t include this satellite." : "A complete orbit is unavailable for this interval."}</p></div>` : ""}
    ${instrumentList(body.instruments)}
    <div class="orbit-facts">${facts.map(([label, value, id]) => `<div><small>${label}</small><strong${id ? ` id="${id}"` : ""}>${esc(value)}</strong></div>`).join("")}</div>
    ${satellite && !body.untracked ? '<p class="position-time" id="position-time"></p>' : ""}
    ${healthUrl ? `<a class="study-link soh-link" href="${esc(healthUrl)}"${healthPage ? ` data-page="${esc(healthPage)}"` : ""}><span><b>State of Health</b><small>Open SOH dashboard</small></span>${icon("arrow-right", 16)}</a>` : ""}
    ${related ? `<h3>Related Phenomenologies</h3>${related}` : ""}
    ${satellite ? `<p class="note">NORAD ${esc(body.id)}${elements?.OBJECT_ID ? " · " + esc(elements.OBJECT_ID) : ""}${body.untracked ? "" : "<br>SGP4 estimate"}${body.epoch ? " · Epoch " + dateLabel(body.epoch) + " UTC" : ""}</p>` : ""}`;
}

function groupBrowser({ panel, groups, sats, ground, tab, hidden, enabledGround, groupColor,
  showPaths, expanded, select, changeTab, expand, togglePaths, refresh, search }) {
  const satellite = tab === "satellites";
  const groupsHTML = groups.map((g) => {
    const members = sats.filter(s => s.group === g);
    const matches = members.filter(s => [g,s.name,s.id,s.agency,...(s.instruments || [])].join(" ").toLowerCase().includes(search.toLowerCase()));
    if (!matches.length) return "";
    const open = expanded === g || !!search;
    return `<div class="group ${hidden.has(g) ? "muted" : ""}">
      <button class="row" data-group="${esc(g)}" aria-expanded="${open}">
        <i style="--tone:${groupColor(g)}"></i>${esc(g)}<small>${matches.length}</small>${icon(open ? "chevron-up" : "chevron-down", 14)}
      </button>
      <button class="icon" data-eye="${esc(g)}" aria-label="Toggle ${esc(g)}" aria-pressed="${!hidden.has(g)}">${icon(hidden.has(g) ? "eye-off" : "eye", 16)}</button>
    </div>
    ${open ? matches.map(s => `<button class="child" data-sat="${esc(s.id)}">${icon("satellite", 15)}${esc(s.name)}${s.positions ? icon("crosshair",14) : "<small>No track</small>"}</button>`).join("") : ""}`;
  }).join("");
  const sites = ground.map((group, i) => {
    const matches = group.records.map((r,id)=>({r,id})).filter(({r}) =>
      [group.name, r.label, r.id].join(" ").toLowerCase().includes(search.toLowerCase()));
    if (!matches.length) return "";
    const open = expanded === group.name || !!search;
    return `<div class="group">
      <button class="row" data-group="${esc(group.name)}" aria-expanded="${open}">
        <i style="--tone:${i ? "#ffbe5e" : "#7df2c9"}"></i>${esc(group.name)}<small>${matches.length}</small>${icon(open ? "chevron-up" : "chevron-down", 14)}
      </button>
      <button class="icon" data-ground="${i}" aria-label="Toggle ${esc(group.name)}" aria-pressed="${enabledGround.has(i)}">${icon(enabledGround.has(i) ? "eye" : "eye-off",16)}</button></div>
      ${open ? matches.map(({r,id}) => `<button class="child" data-station="${i}:${id}">${icon("map-pin",14)}<span>${esc(r.label)}</span>${icon("crosshair",14)}</button>`).join("") : ""}`;
  }).join("");
  const sw = (id, text, glyph, on) => `<button id="${id}" role="switch" aria-checked="${on}">${icon(glyph,16)}${text}<b></b></button>`;
  panel.innerHTML = `<div class="panel-heading"><h2>${icon("satellite",19)}Bodies</h2></div>
    <div class="tabs">
      ${sats.length ? `<button class="${satellite ? "active" : ""}" id="sats">Satellites <small>${sats.length}</small></button>` : ""}
      ${ground.length ? `<button class="${!satellite ? "active" : ""}" id="sites">Ground <small>${ground.reduce((n,g)=>n+g.records.length,0)}</small></button>` : ""}
    </div>
    <label class="body-search">${icon("search",15)}<input type="search" id="body-search" aria-label="Find a body" value="${esc(search)}" placeholder="${satellite ? "Find a satellite or group" : "Find a station"}"></label>
    <div class="source-list">${(satellite ? groupsHTML : sites) || '<p class="note">No matching bodies</p>'}</div>
    <div class="panel-foot">${satellite ? sw("all-sats","Satellites","satellite",hidden.size !== groups.length) +
      sw("trails","Orbit paths","orbit",showPaths) : sw("ground-all","All stations","map-pin",enabledGround.size === ground.length)}</div>`;
  $("#body-search").oninput = (e) => {
    const cursor = e.target.selectionStart;
    refresh(e.target.value);
    $("#body-search").focus();
    $("#body-search").setSelectionRange(cursor, cursor);
  };
  panel.onclick = (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    const { group, eye, sat, ground: groupId, station } = b.dataset;
    if (sat) return select(sat, true);
    if (station) {
      enabledGround.add(+station.split(":")[0]);
      return select(station, true);
    }
    if (b.id === "all-sats") {
      if (hidden.size === groups.length) hidden.clear();
      else groups.forEach(g=>hidden.add(g));
    }
    if (b.id === "ground-all") {
      if (enabledGround.size === ground.length) enabledGround.clear();
      else ground.forEach((_,i)=>enabledGround.add(i));
    }
    if (b.id === "trails") togglePaths();
    if (eye) hidden.has(eye) ? hidden.delete(eye) : hidden.add(eye);
    if (groupId != null) enabledGround.has(+groupId) ? enabledGround.delete(+groupId) : enabledGround.add(+groupId);
    if (group) expand(group === expanded ? null : group);
    const tabs = b.id === "sats" || b.id === "sites";
    if (tabs) changeTab(b.id === "sats" ? "satellites" : "ground");
    const top = tabs ? 0 : $(".source-list").scrollTop;
    refresh(tabs ? "" : search);
    $(".source-list").scrollTop = top;
  };
}
