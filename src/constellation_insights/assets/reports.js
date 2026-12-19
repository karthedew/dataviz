// One navigation contract for served, embedded and exported notebook views.
function notebookViews(model, { link, query, view, storm, report }) {
  const { kind, snapshot, analysisUrl, rows, solarEvents, volcanology } = model;
  const lightning = kind === "lightning";
  const event = storm || (report && stormReportSelected(model, query));
  const flares = solarEvents && view !== "story" && (!report || query.has("flares"));
  const periods = model.period || (flares ? solarEvents : volcanology);
  const start = periods?.start ?? rows?.[0]?.time;
  const end = periods?.end ?? rows?.at(-1)?.time;
  const range = model.period ? `${dateLabel(start)} – ${dateLabel(end)} UTC`
    : !start || event ? "" : `${dateLabel(start, "date")} – ${dateLabel(end, "date")}, ${new Date(end).getUTCFullYear()} UTC`;
  const selected = new URLSearchParams();
  for (const key of ["min", "row", "story", "storm", "product", "volcano", "radius", "locations", "flare", "day"]) {
    if (query.has(key)) selected.set(key, query.get(key));
  }
  if (!flares) for (const key of ["locations", "flare", "day"]) selected.delete(key);
  if (!event) {
    selected.delete("storm");
    selected.delete("product");
  }
  if (lightning && event) selected.set("tab", "events");
  if (lightning || !report || event || flares) selected.delete("story");
  if (event || view === "story") {
    selected.delete("min");
    selected.delete("row");
  }
  const modes = (key, text, active) => {
    const params = new URLSearchParams(selected);
    if (key === "story" || key === "observations") params.delete("story");
    if (flares && (key === "bulletin" || key === "briefing")) params.set("flares", "1");
    if (key === "storm") {
      params.delete("row");
      params.delete("min");
    }
    params.set("view", key);
    return link(kind, text, "view-link" + (active ? " current" : ""), "?" + esc(params.toString()));
  };
  const special = lightning ? "" : [
    model.finding && !storm && !report && view !== "story" && '<button class="view-link" id="finding-jump">Findings ↓</button>',
    model.storms && modes("storm", "Storm replay", storm),
    model.story && modes("story", "Story", view === "story"),
  ].filter(Boolean).join("");
  const analyze = new URLSearchParams({study:event ? "storms" : kind, snapshot});
  if (model.period) {
    analyze.set("from", new Date(start).toISOString());
    analyze.set("to", new Date(end).toISOString());
  }
  if (flares) analyze.set("flares", "1");
  for (const [key,value] of selected) analyze.set(key,value);
  return `<div class="study-heading study-nav">
    <div class="study-title">${icon(model.icon || model.studies[kind]?.icon,23)}
      <h1>${esc(model.title || model.studies[kind].title)}</h1></div>
    <span class="date-range" id="study-period">${range}</span>
    <div class="study-modes" aria-label="Notebook views">
      ${modes("observations", "Observations", !report && (lightning || !storm) && view !== "story")}
      ${modes("briefing", "Briefing", view === "briefing" || view === "presentation")}
      ${modes("bulletin", "Bulletin", view === "bulletin")}
    </div>
    ${special ? `<div class="special">${special}</div>` : ""}
    ${analysisUrl ? `<a id="analyze" target="_blank" rel="noopener noreferrer" href="${esc(analysisUrl + "?" + analyze)}">Analysis ${icon("arrow-up-right",15)}</a>` : ""}
  </div>${model.period?.partial ? coverageNotice(model.period) : ""}`;
}

function stormReportSelected(model, query) {
  if (!model.storms) return false;
  if (model.kind !== "lightning") return query.has("storm");
  return query.get("tab") === "events"
    || (query.get("tab") !== "measurements" && query.has("storm"));
}

// A single set of findings feeds both formats. Each bar counts records,
// never a rate or a sum of unlike physical measurements.
function observationBins(rows, step, start, end) {
  const first = Math.floor(start / step) * step;
  const bins = Array.from({ length: Math.floor((end - first) / step) + 1 }, (_, i) => ({
    label: dateLabel(first + i * step, step < 86400000 ? "time" : "date"),
    count: 0,
  }));
  for (const row of rows) {
    const at = Math.floor((row.time - first) / step);
    if (bins[at]) bins[at].count++;
  }
  return bins;
}

function measurementBrief(model, query) {
  let { source, rows, title } = model;
  let scope = source.variable;
  let storm = false;
  if (stormReportSelected(model, query)) {
    const selected = stormSelection(stormSources(model.storms, model.products),
      query.get("product"), query.get("storm"));
    rows = selected.choice.rows;
    source = selected.source.spec.source;
    title = selected.choice.title;
    scope = selected.source.title;
    storm = true;
  }
  const cutoff = Number.parseFloat(query.get("min"));
  const filtered = !storm && Number.isFinite(cutoff);
  const [chapter, bin] = (query.get("story") || "").split(".").map(Number);
  const group = storm ? null : model.story?.chapters[chapter - 1]?.bins[bin - 1];
  const subset = group?.indices?.length ? new Set(group.indices) : null;
  if (subset) scope += " · " + group.label;
  const visible = rows.filter((r,i) => (!filtered || r.value >= cutoff) && (!subset || subset.has(i)));
  if (!visible.length) return null;
  const ranked = [...visible].sort((a,b) => b.value - a.value);
  const n = ranked.length;
  const median = (ranked[Math.floor(n / 2)].value + ranked[Math.floor((n - 1) / 2)].value) / 2;
  const peak = ranked[0];
  const point = !storm && query.has("row") ? rows[Number(query.get("row"))] : null;
  const selected = point && visible.includes(point) ? point : peak;
  const unit = v => number(v) + " " + source.unit;
  const start = !storm && model.period ? model.period.start : rows[0].time;
  const end = !storm && model.period ? model.period.end - 1 : rows.at(-1).time;
  const bins = observationBins(visible, storm ? 60_000 : 86400000, start, end);
  const busiest = bins.reduce((a,b) => a.count >= b.count ? a : b);
  const sample = storm ? "flashes" : "observations";
  const interval = storm ? "minute" : "day";
  const date = r => dateLabel(r.time) + " UTC";
  const place = r => r.lat == null ? "" : ` at ${r.lat.toFixed(2)}°, ${r.lon.toFixed(2)}°`;
  const limits = {
    fire: "A thermal pixel can come from a wildfire, volcanic activity or another heat source. Multiple pixels may cover the same source.",
    lightning: storm ? "Counts are specific to the selected storm window and detection method." : "The weekly sample is separate from the continuous flashes in a storm replay.",
    weather: "Each row is a station report. Changes in station coverage affect the distribution.",
    earthquake: "These counts describe the saved catalog and depend on its magnitude and reporting limits.",
    space_weather: "Flux samples are interval maxima. Use the flare catalog to count distinct events.",
  };
  const inclusion = subset ? "The selected story group contains " + number(n) + " of " + number(rows.length) + " observations." : filtered ? `The minimum of ${unit(cutoff)} retained ${number(n)} of ${number(rows.length)} records.` :
    `The sample contains ${number(n)} ${sample} between ${date(rows[0])} and ${date(rows.at(-1))}.`;
  return {
    title, scope: scope + (filtered ? " · ≥ " + unit(cutoff) : ""), start, end,
    metrics: [[number(n), storm ? "Flashes" : "Observations"], [unit(median), "Median"], [unit(peak.value), "Maximum"]],
    sections: [
      ["Observations", inclusion + ` The median was ${unit(median)}, with values ranging from ${unit(ranked.at(-1).value)} to ${unit(peak.value)}.`],
      ["Timing", `The highest record count in a UTC ${interval} was ${number(busiest.count)} (${busiest.label}). The highest reading came from ${peak.label}${place(peak)} on ${date(peak)}.`],
      [selected !== peak ? "Selected observation" : "Interpretation", selected !== peak
        ? `${selected.label} measured ${unit(selected.value)}${place(selected)} on ${date(selected)}. ${limits[model.kind] || ""}`
        : limits[model.kind] || source.description],
    ],
    chart: `Saved ${sample} by UTC ${interval}`, bins, sources:[source],
    table: ["Highest readings", ranked.slice(0,5).map(r=>[r.label,date(r),unit(r.value)])],
    method: source.description,
  };
}

function volcanoBrief(spec, query) {
  if (!spec) return null;
  const site = spec.choices.find(s => s.id === query.get("volcano")) ||
    spec.choices.find(s => s.id === spec.initial);
  const requested = Number(query.get("radius"));
  const radius = [5,10,25,50].includes(requested) ? requested : spec.radius;
  const [thermal, quakes, notices] = localActivity(site, radius).map(layer => layer.rows);
  const heat = highestReading(thermal), quake = highestReading(quakes), latest = notices.at(-1);
  return {
    title:site.name, scope:`Within ${radius} km of the summit`, start:spec.start, end:spec.end,
    metrics:[[number(thermal.length),"Thermal pixels"],[number(quakes.length),"Earthquakes"],[number(notices.length),"USGS notices"]],
    sections:[
      ["Thermal detections", `The archive contains ${number(thermal.length)} thermal pixels within ${radius} km of ${site.name}.` +
        (heat ? ` The highest radiative power was ${number(heat.value)} MW, ${number(heat.distance_km)} km from the summit on ${dateLabel(heat.time)} UTC.` : "")],
      ["Seismicity", `The catalog contains ${number(quakes.length)} nearby earthquakes.` +
        (quake ? ` The largest was magnitude ${number(quake.value)} on ${dateLabel(quake.time)} UTC.` : "")],
      ["USGS notices", latest ? `The most recent of ${notices.length} archived notices was “${latest.title}” on ${dateLabel(latest.time)} UTC. ${latest.summary || ""}` :
        "The archive contains no matching USGS notices for this interval."],
    ],
    chart:"Thermal pixels by UTC day", bins:observationBins(thermal,86400000,spec.start,spec.end),
    table:["USGS publications", [...notices].reverse().slice(0,4).map(r=>[r.title,dateLabel(r.time)+" UTC",""])],
    method:"The radius applies to detections and earthquakes. Notices are linked to the volcano and can cover a wider region. Proximity alone cannot establish volcanic origin. Archived reports do not establish current hazards.",
    sources:spec.sources,
  };
}

function flareBrief(spec, query) {
  const day = query.get("day");
  const events = filterFlares(spec.events, day, query.get("locations"))
    .sort((a,b) => solarFlareStrength(b) - solarFlareStrength(a));
  if (!events.length) return null;
  const peak = events[0];
  const selected = events.find(e => e.id === query.get("flare")) || peak;
  const region = solarRegionFor(selected, spec.regions);
  const mapped = events.filter(solarDiskPoint).length;
  const summary = solarFlareCounts({ ...spec, events });
  const bins = summary.classes.map(label => ({label, count:summary.counts[label]}));
  const where = {mapped:"On disk",event:"Flare positions",region:"Region centers"};
  return {
    title:"Solar flares", scope:(where[query.get("locations")] || "All locations") + " · " + (day || "Full range"),
    start:day ? Math.max(summary.from, Date.parse(day)) : summary.from,
    end:day ? Math.min(summary.to, Date.parse(day)+86399999) : summary.to,
    metrics:[[number(events.length),"Flares"],[peak.class,"Strongest"],[number(mapped),"On disk"]],
    sections:[
      ["Flare activity", `The selected catalog contains ${events.length} flares. The strongest was ${peak.class}, peaking on ${dateLabel(Date.parse(peak.peak))} UTC.`],
      ["Class distribution", bins.map(b=>b.label+" class "+b.count).join(", ") + `. Of these events, ${mapped} have a reported or inferred position on the visible disk.`],
      ["Selected flare", `The ${selected.class} flare peaked on ${dateLabel(Date.parse(selected.peak))} UTC. ` +
        (region ? `The associated sunspot group was active region ${region.id}, reported on ${dateLabel(Date.parse(region.time))} UTC.` :
         "There was no matching active-region report in the archive.")],
    ],
    chart:"Flare counts by GOES class", bins,
    table:["Strongest flares",events.slice(0,5).map(e=>[e.region ? "AR "+e.region : "Unassigned",dateLabel(Date.parse(e.peak))+" UTC",e.class])],
    sources:spec.sources, method:spec.description,
  };
}

function reportData(model, query) {
  if (model.kind === "volcanology") return volcanoBrief(model.volcanology, query);
  if (model.solarEvents && query.has("flares")) return flareBrief(model.solarEvents, query);
  return measurementBrief(model, query);
}

// All text from the catalog, published snapshot or query is escaped here.
function reportBars({ chart, bins }) {
  const max = Math.max(1, ...bins.map(b=>b.count));
  const every = Math.max(1, Math.ceil(bins.length / 7));
  return `<figure class="report-chart"><figcaption>${esc(chart)}</figcaption>
    <div class="bar-field">${bins.map(({label,count},i) => `<div class="report-bar"
      aria-label="${esc(label)}, ${number(count)}" title="${esc(label)} · ${number(count)}">
      <b style="height:${100*count/max}%" class="${count === max ? "max-bar" : ""}">
        ${bins.length <= 10 || (count === max && i === bins.findIndex(b=>b.count === max)) ? `<span>${number(count)}</span>` : ""}
      </b>${i % every === 0 || bins.length <= 10 ? `<small>${esc(label)}</small>` : ""}</div>`).join("")}
    </div></figure>`;
}

function reportTable([heading, records]) {
  const readings = records.some(record => record[2]);
  return `<div class="report-table"><h3>${esc(heading)}</h3>
    ${records.length ? `<table><thead><tr><th scope="col">Record</th><th scope="col">Time (UTC)</th>${readings ? '<th scope="col">Reading</th>' : ""}</tr></thead>
      <tbody>${records.map(([label, time, reading]) => `<tr><td>${esc(label)}</td><td><time>${esc(time)}</time></td>${readings ? `<td><strong>${esc(reading)}</strong></td>` : ""}</tr>`).join("")}</tbody></table>` :
      "<p>No matching records in the saved interval.</p>"}</div>`;
}

function mountReport(model, query, view) {
  const host = $("#briefing");
  const data = reportData(model, query);
  if (!data) {
    host.innerHTML = "<h2>No matching records</h2><p>Change the selection in Observations to prepare this report.</p>";
    return;
  }
  const { title, scope, start, end, metrics, sections, sources, method } = data;
  const period = `${dateLabel(start)} – ${dateLabel(end)}, ${new Date(end).getUTCFullYear()} UTC`;
  const readings = `<dl class="report-metrics">${metrics.map(([value,label]) =>
    `<div><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`).join("")}</dl>`;
  const provenance = `<div class="report-source"><h3>Coverage and sources</h3>
    <p>${esc(method)} Counts reflect saved records. Missing coverage and partial UTC intervals can affect comparisons.</p>
    ${sources.map(s => {
      const url = s.source_url || s.url;
      return /^https:\/\//.test(url) ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(s.agency || s.name || "Source data")} ${icon("arrow-up-right",13)}</a>` : "";
    }).join("")}
    <small>Icechunk snapshot · ${esc(model.snapshot)}</small></div>`;
  const chart = reportBars(data);
  const table = reportTable(data.table);
  if (view === "bulletin") {
    const headings = [sections[0][0], sections[1][0], data.table[0], sections[2][0], "Coverage and sources"];
    const section = (index, content, heading = true) => `<section class="bulletin-section" id="report-section-${index}" tabindex="-1">
      <span class="section-number">${String(index + 1).padStart(2, "0")}</span>
      ${heading ? `<h3>${esc(headings[index])}</h3>` : ""}${content}</section>`;
    host.innerHTML = `<div class="bulletin-layout">
      <nav class="bulletin-toc" aria-label="In this bulletin"><h3>In this bulletin</h3>
        ${headings.map((heading, index) => `<button type="button" data-report-section="${index}" aria-controls="report-section-${index}">${esc(heading)}</button>`).join("")}
      </nav>
      <article class="bulletin">
        <header class="bulletin-header">
          <div class="report-top">${icon("file-text",16)} Observation bulletin
            <button id="print-report">Print / PDF ${icon("arrow-up-right",14)}</button></div>
          <h2>${esc(title)}</h2><p class="bulletin-subtitle">${esc(scope)}</p>
          <dl class="bulletin-meta"><div><dt>Prepared by</dt><dd>Constellation Insights</dd></div>
            <div><dt>Reporting interval</dt><dd>${period}</dd></div></dl>
          <div class="bulletin-abstract"><small>Abstract</small><p>${esc(sections[0][1])}</p></div>
        </header>
        ${readings}
        ${section(0, `<p>${esc(method)}</p>${chart}<p class="figure-note"><b>Figure 1.</b> ${esc(data.chart)}. Each bar counts records in the selected data.</p>`)}
        ${section(1, `<p>${esc(sections[1][1])}</p>`)}
        ${section(2, table, false)}
        ${section(3, `<aside class="report-callout"><p>${esc(sections[2][1])}</p></aside>`)}
        ${section(4, provenance, false)}
      </article></div>`;
    $("#print-report").onclick = () => window.print();
    // The exported notebook owns location.hash, so section jumps stay local.
    const contents = host.querySelectorAll("[data-report-section]");
    for (const button of contents) button.onclick = () => {
      const target = host.querySelector(`#report-section-${button.dataset.reportSection}`);
      target.scrollIntoView({ block:"start", behavior:"smooth" });
      target.focus({ preventScroll:true });
      for (const item of contents) item.setAttribute("aria-current", item === button ? "location" : "false");
    };
    return () => { for (const button of contents) button.onclick = null; };
  }
  let page = 0;
  let disposed = false, nativeFullscreen = false, previousFocus;
  host.innerHTML = `<article class="deck" aria-label="${esc(title)} briefing" aria-roledescription="carousel">
    <div class="deck-top"><span class="deck-label">${icon("chart-line",17)} Briefing</span>
      <button id="present-briefing" type="button">${icon("maximize",16)} Present fullscreen</button>
      <button id="exit-briefing" type="button" hidden>${icon("minimize",16)} Exit presentation</button></div>
    <div id="slide" aria-live="polite" aria-atomic="true" aria-roledescription="slide"></div>
    <footer class="deck-footer"><span class="deck-context">${esc(title)} · ${period}</span>
      <div class="deck-controls">${btn("prev-slide","Previous slide","chevron-left")}<span id="slide-index"></span>
      ${btn("next-slide","Next slide","chevron-right")}</div></footer>
    <div class="deck-progress" aria-hidden="true"><span id="slide-progress"></span></div>
  </article>`;
  function change(delta) {
    page = Math.max(0,Math.min(sections.length - 1,page + delta));
    $("#prev-slide").disabled = page === 0;
    $("#next-slide").disabled = page === sections.length - 1;
    $("#slide-index").textContent = (page+1) + " / " + sections.length;
    $("#slide-progress").style.width = 100 * (page + 1) / sections.length + "%";
    const [name, text] = sections[page];
    $("#slide").setAttribute("aria-label", `${page + 1} of ${sections.length}: ${page === 0 ? title : name}`);
    $("#slide").innerHTML = `<div class="slide-layout">
      <div class="slide-copy"><small class="slide-kicker">${esc(scope)}</small>
        <h2>${esc(page === 0 ? title : name)}</h2><p>${esc(text)}</p>
        ${page === 0 ? `<ol class="slide-agenda" aria-label="In this briefing">${sections.map(([heading]) => `<li>${esc(heading)}</li>`).join("")}</ol>` : ""}</div>
      <div class="slide-visual">${[chart + readings, table, provenance][page]}</div>
    </div>`;
    $("#slide").scrollTop = 0;
  }
  $("#prev-slide").onclick = () => change(-1);
  $("#next-slide").onclick = () => change(1);
  function presentation(active) {
    host.classList.toggle("presenting", active);
    $("#present-briefing").hidden = active;
    $("#exit-briefing").hidden = !active;
  }
  async function exit() {
    presentation(false);
    if (document.fullscreenElement === host) await document.exitFullscreen().catch(() => {});
    previousFocus?.focus();
  }
  $("#present-briefing").onclick = async () => {
    previousFocus = document.activeElement;
    presentation(true);
    $("#exit-briefing").focus();
    // Embedded notebooks may disallow the browser Fullscreen API. The same
    // presentation stage still fills their available viewport.
    try { await host.requestFullscreen?.(); } catch { /* Keep viewport presentation. */ }
    if (disposed || !host.classList.contains("presenting")) {
      if (document.fullscreenElement === host) await document.exitFullscreen().catch(() => {});
      return;
    }
    nativeFullscreen = document.fullscreenElement === host;
  };
  $("#exit-briefing").onclick = exit;
  function fullscreen() {
    const active = document.fullscreenElement === host;
    if (nativeFullscreen && !active) {
      presentation(false);
      previousFocus?.focus();
    }
    nativeFullscreen = active;
  }
  function arrows(e) {
    if (e.altKey || e.metaKey || e.ctrlKey || e.defaultPrevented || e.isComposing ||
        e.target.closest("input,select,textarea,[contenteditable],nav,dialog,[role=dialog]") || $("dialog[open]")) return;
    if (e.key === "Escape" && host.classList.contains("presenting")) {
      e.preventDefault();
      exit();
      return;
    }
    if (e.key === " " && e.target.closest("button,a")) return;
    const delta = {ArrowLeft:-1, ArrowRight:1, PageUp:-1, PageDown:1,
      Home:-sections.length, End:sections.length, " ":e.shiftKey ? -1 : 1}[e.key];
    if (delta === undefined) return;
    e.preventDefault();
    change(delta);
  }
  change(0);
  document.addEventListener("keydown", arrows);
  document.addEventListener("fullscreenchange", fullscreen);
  return () => {
    disposed = true;
    document.removeEventListener("keydown", arrows);
    document.removeEventListener("fullscreenchange", fullscreen);
    host.classList.remove("presenting");
    if (document.fullscreenElement === host) document.exitFullscreen().catch(() => {});
  };
}
