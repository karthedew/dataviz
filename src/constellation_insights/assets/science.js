// Standalone storm figures have no parent notebook directory.
function scienceHeading(model) {
  return `<div class="study-heading"><div class="study-title">
    ${icon(model.icon,23)}<h1>${esc(model.title)}</h1>
    <span class="provider">${esc(model.storms.source.agency)} · GLM</span></div>
    <span class="date-range" id="study-period"></span>
    ${btn("info", "About the data", "info")}</div>`;
}

// Keep the native link current for keyboard, middle-click and copy-link actions.
function setAnalysisParameter(key, value) {
  const links = document.querySelectorAll("#analyze, a.view-link");
  for (const link of links) {
    const offline = link.hash.startsWith("#");
    const params = new URLSearchParams(offline ? link.hash.split("?")[1] : link.search);
    if (value == null) params.delete(key);
    else params.set(key, value);
    if (offline) link.hash = link.hash.split("?")[0] + "?" + params;
    else link.search = params.toString();
  }
}

function studyCharts({source, kind}) {
  const diagnostics = `<section class="study-plots" id="study-diagnostics" aria-label="Selected observations"></section>`;
  if (kind === "space_weather") return diagnostics;
  return `<div class="study-charts">${["series", "hist"]
    .map(
      (key, i) => `
    <section class="panel"><h3>${icon(i ? "chart-no-axes-column" : "chart-line", 16)}${
      i ? "Distribution" : "Time series"
    }
      <small>${esc(source.variable)} (${esc(source.unit)})</small></h3>
      <div class="chart-area" id="${key}"></div></section>`,
    )
    .join("")}</div>${diagnostics}`;
}

// Lightning events are a section of Observations, including older replay links.
function lightningQuery(query, defaultView) {
  const params = new URLSearchParams(query);
  const view = params.get("view") ?? defaultView;
  if (view === "storm" || (!params.has("view") && params.has("storm") && params.get("tab") !== "measurements")) {
    params.set("view", "observations");
    params.set("tab", "events");
  } else if (view === "story") {
    params.set("view", "observations");
    for (const key of ["story", "chapter", "tab", "storm", "product"]) params.delete(key);
  }
  return params;
}

function lightningExplorer({ link, query, events = false }) {
  const tabs = [["measurements", "Measurements"], ["events", "Events"]].map(([key, label]) => {
    const params = new URLSearchParams(query);
    params.set("view", "observations");
    params.set("tab", key);
    for (const name of ["story", "chapter", "play"]) params.delete(name);
    if (key === "measurements") for (const name of ["storm", "product"]) params.delete(name);
    else for (const name of ["min", "row"]) params.delete(name);
    const active = events === (key === "events");
    return link("lightning", label, "lightning-tab" + (active ? " active" : ""), "?" + esc(params))
      .replace("<a ", `<a data-lightning-tab="${key}"${active ? ' aria-current="page"' : ""} `);
  }).join("");
  return `<div class="panel-heading"><h2>Lightning explorer</h2>${btn("collapse", "Hide lightning explorer", "panel-right-close")}</div>
    <nav class="lightning-tabs" aria-label="Lightning observations">${tabs}</nav>`;
}

function studySummary(model, { legend, min, max, peak, compareLayers, explorer = "" }) {
  const { source, rows } = model;
  return `${explorer || `<div class="panel-heading"><h2>${esc(source.variable)}</h2>${model.kind === "space_weather" ? "" : btn(
    "collapse",
    "Hide observations",
    "panel-left-close",
  )}</div>`}
    <div class="study">
      ${explorer ? `<h3 class="measurement-label">${esc(source.variable)} · ${esc(source.unit)}</h3>` : ""}
      <div class="measures">
        <button id="records" title="Explore observations"><small>Observations ${icon(
          "arrow-up-right",
          12,
        )}</small><strong id="count"></strong></button>
        <div><small>Median</small><strong id="median"></strong></div>
        <button id="peak" title="Inspect highest reading"><small>Highest ${icon(
          "arrow-up-right",
          12,
        )}</small><strong>${number(max)} <em>${esc(source.unit)}</em></strong></button>
        <div><small>Lowest</small><strong id="low"></strong></div>
      </div>
      <div class="filter">
        <label for="threshold">Minimum ${esc(source.unit)} <output id="minimum"></output></label>
        <input id="threshold" style="background:${legend}" type="range" min="${min}" max="${max}" step="any" value="${min}">
        <div><span>${number(min)}</span><span>${number(max)}</span></div>
      </div>
      <section class="ranked"><h3>Highest readings</h3><div id="ranking"></div></section>
      ${compareLayers(rows[peak].time, "Compare layers at peak")}
      <a href="${esc(
        source.source_url,
      )}" target="_blank" rel="noopener noreferrer">Source data ${icon("arrow-up-right", 14)}</a>
    </div>`;
}

function drawStudy(model, filter, select) {
  const { rows, source, color } = model;
  const visible = rows.map((r, id) => ({ ...r, id })).filter((r) => r.value >= filter);
  setAnalysisParameter("min", visible.length < rows.length ? filter : null);
  let highlight;
  if ($("#series")) {
    const inspect = i => select(visible[i].id, true);
    highlight = chartView($("#series"), visible, "timeseries", color, source.unit, inspect,
      model.body !== "sun" || visible.length < rows.length, model.period);
    chartView($("#hist"), visible, "histogram", color, source.unit, inspect);
  }
  if (!$("#count")) return highlight;
  const sorted = visible.slice().sort((a, b) => b.value - a.value);
  const diagnostic = $("#study-diagnostics");
  diagnostic.innerHTML = studyDiagnostics(model, sorted);
  diagnostic.onclick = (event) => {
    const button = event.target.closest("[data-extreme]");
    if (!button) return;
    select(+button.dataset.extreme, true);
    $(".dashboard-core").scrollIntoView({ block: "center" });
  };
  const n = sorted.length;
  const median = (sorted[Math.floor(n / 2)].value + sorted[Math.floor((n - 1) / 2)].value) / 2;
  const reading = (v) => `${number(v)} <em>${esc(source.unit)}</em>`;
  $("#count").textContent = number(n);
  $("#low").innerHTML = reading(sorted.at(-1).value);
  $("#median").innerHTML = reading(median);
  $("#minimum").textContent = number(filter);
  const ranking = $("#ranking");
  ranking.innerHTML = sorted
    .slice(0, 4)
    .map(
      (r) => `<button data-obs="${r.id}">
    <span title="${esc(r.label)}">${esc(r.label)}<small>${dateLabel(
      r.time,
    )} UTC</small></span><b>${number(r.value)}</b></button>`,
    )
    .join("");
  ranking.onclick = (e) => {
    const row = e.target.closest("[data-obs]");
    if (row) select(+row.dataset.obs, true);
  };
  return highlight;
}
