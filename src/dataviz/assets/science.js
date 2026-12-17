// Shared scaffolding for independent science notebooks, including the storm player.
function scienceHeading(model, storm, link, story, disk = false) {
  const { title, icon: glyph, rows, storms, studies } = model;
  const source = storm ? storms.source : model.source;
  const date = disk
    ? `${dateLabel(model.solarEvents.start, "date")} – ${dateLabel(model.solarEvents.end, "date")}, ${new Date(model.solarEvents.end).getUTCFullYear()} UTC`
    : storm
    ? ""
    : `${dateLabel(rows[0].time, "date")} – ${dateLabel(rows.at(-1).time, "date")}, ${new Date(
        rows.at(-1).time,
      ).getUTCFullYear()} UTC`;
  const modes =
    studies && (model.story || storms)
      ? `<div class="study-modes" aria-label="Study views">
      ${storms ? link("lightning", "Storm replay", storm ? "current" : "", "?view=storm") : ""}
      ${link(
        model.kind,
        storms ? "Weekly sample" : model.solarEvents ? "3D system" : "Dashboard",
        !storm && !story && !disk ? "current" : "",
        storms ? "?view=weekly" : "?view=dashboard",
      )}
      ${model.solarEvents ? link(model.kind, "2D flares &amp; forecast", disk ? "current" : "", "?view=flares") : ""}
      ${model.story ? link(model.kind, "Story", story ? "current" : "", "?view=story") : ""}
      </div>`
      : "";
  let analysis = "";
  if (model.analysisUrl && !disk) {
    const params = new URLSearchParams({
      study: storm ? "storms" : model.kind,
      snapshot: model.snapshot,
    });
    if (storm) params.set("storm", storms.initial);
    analysis = `<a id="analyze" href="${esc(model.analysisUrl + "?" + params)}"
      target="_blank" rel="noopener noreferrer" title="Analyze these observations in a new tab">
      Analyze ${icon("arrow-up-right", 15)}</a>`;
  }
  return `<div class="study-heading"><div class="study-title">
    ${icon(glyph, 23)}<h1>${esc(title)}</h1>
    <span class="provider">${disk ? "NOAA SWPC" : esc(source.agency)}${storm ? " · GLM" : ""}</span></div>
    <span class="date-range" id="study-period">${date}</span>${modes}${analysis}
    ${studies ? "" : btn("info", "About the data", "info")}</div>`;
}

// Keep the native link current for keyboard, middle-click and copy-link actions.
function setAnalysisParameter(key, value) {
  const link = $("#analyze");
  if (!link) return;
  const params = new URLSearchParams(link.search);
  if (value == null) params.delete(key);
  else params.set(key, value);
  link.search = params.toString();
}

function studyCharts(source) {
  return `<div class="study-charts">${["series", "hist"]
    .map(
      (key, i) => `
    <section class="panel"><h3>${icon(i ? "chart-no-axes-column" : "chart-line", 16)}${
      i ? "Distribution" : "Time series"
    }
      <small>${esc(source.variable)} (${esc(source.unit)})</small></h3>
      <div class="chart-area" id="${key}"></div></section>`,
    )
    .join("")}</div>`;
}

function studySummary(model, { legend, min, max, peak, compareLayers }) {
  const { source, rows } = model;
  return `<div class="panel-heading"><h2>${esc(source.variable)}</h2>${btn(
    "collapse",
    "Hide observations",
    "panel-left-close",
  )}</div>
    <div class="study">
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
  const highlight = chartView(
    $("#series"),
    visible,
    "timeseries",
    color,
    source.unit,
    (i) => select(visible[i].id, true),
    model.body !== "sun" || visible.length < rows.length,
  );
  chartView($("#hist"), visible, "histogram", color, source.unit, (i) =>
    select(visible[i].id, true),
  );
  if (!$("#count")) return highlight;
  const sorted = visible.slice().sort((a, b) => b.value - a.value);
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
