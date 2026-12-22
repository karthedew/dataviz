// Operational readings have their own dashboard, outside phenomenology views.
function sohSeries(rows) {
  const groups = new Map();
  for (const row of rows) {
    const key = JSON.stringify([row.metric, row.register || "", row.unit || ""]);
    if (!groups.has(key)) groups.set(key, { metric: row.metric, register: row.register, unit: row.unit, rows: [] });
    groups.get(key).rows.push(row);
  }
  return [...groups.values()].map(group => ({
    ...group, rows: [...group.rows].sort((a, b) => a.time - b.time),
  })).sort((a, b) => a.metric.localeCompare(b.metric) || (a.register || "").localeCompare(b.register || ""));
}

function sohStamp(time) {
  return new Date(time).toISOString().replace("T", " ").slice(0, 19) + " UTC";
}

function sohNumber(value) {
  return value.toLocaleString("en-US", {maximumSignificantDigits:7});
}

function sohHistory(rows, metric, unit) {
  const samples = rows.filter(row => Number.isFinite(row.value));
  if (samples.length < 2) return "";
  const times = samples.map(row => row.time), values = samples.map(row => row.value);
  const start = Math.min(...times), end = Math.max(...times);
  const low = Math.min(...values), high = Math.max(...values);
  const x = time => 12 + (time - start) / (end - start || 1) * 376;
  const y = value => high === low ? 56 : 96 - (value - low) / (high - low) * 80;
  const points = samples.map(row => `${x(row.time).toFixed(2)},${y(row.value).toFixed(2)}`).join(" ");
  return `<figure class="soh-history"><svg viewBox="0 0 400 112" role="img" aria-label="${esc(metric)}: ${samples.length} recorded samples, ${esc(sohNumber(low))} to ${esc(sohNumber(high))} ${esc(unit || "")}">
    <path class="soh-grid" d="M12 16H388M12 56H388M12 96H388"/>
    <polyline points="${points}"/>
    ${samples.map(row => `<circle cx="${x(row.time).toFixed(2)}" cy="${y(row.value).toFixed(2)}" r="2"><title>${esc(sohStamp(row.time))}: ${esc(sohNumber(row.value))} ${esc(unit || "")}</title></circle>`).join("")}
    </svg><figcaption><span>${esc(dateLabel(start))}</span><span>${esc(dateLabel(end))} UTC</span></figcaption></figure>`;
}

function sohReading(row) {
  if (!row.text && !Number.isFinite(row.value)) return "Unavailable";
  return readingValue(row) + (readingUnit(row) ? `<small>${readingUnit(row)}</small>` : "");
}

function sohCards(rows) {
  return sohSeries(rows).map(group => {
    const latest = group.rows.at(-1), numeric = group.rows.filter(row => Number.isFinite(row.value));
    const recent = group.rows.slice(-10).reverse();
    return `<article class="soh-card">
      <h3>${esc(group.metric)}</h3>${group.register ? `<code>${esc(group.register)}</code>` : ""}
      <div class="soh-value">${sohReading(latest)}</div>
      <time datetime="${new Date(latest.time).toISOString()}">${esc(sohStamp(latest.time))}</time>
      ${sohHistory(group.rows, group.metric, group.unit)}
      <p class="soh-sample-count">${number(group.rows.length)} recorded ${group.rows.length === 1 ? "sample" : "samples"}${numeric.length > 1 ? ` · ${esc(sohNumber(Math.min(...numeric.map(r => r.value))))}–${esc(sohNumber(Math.max(...numeric.map(r => r.value))))} ${esc(group.unit || "")}` : ""}</p>
      <details><summary>Recent readings${group.rows.length > 10 ? " · latest 10" : ""}</summary><div class="soh-table"><table>
        <thead><tr><th scope="col">Recorded UTC</th><th scope="col">Reading</th></tr></thead>
        <tbody>${recent.map(row => `<tr><td>${esc(sohStamp(row.time).replace(" UTC", ""))}</td><td>${sohReading(row)}</td></tr>`).join("")}</tbody>
      </table></div></details>
    </article>`;
  }).join("");
}

function mountSoh(model) {
  const data = model.soh || pages?.overview?.soh;
  const body = data?.bodies.find(item => item.id === model.bodyId);
  const query = new URLSearchParams(pages ? location.hash.split("?")[1] : location.search);
  const link = (slug, text, cls = "", search = "") => {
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
  root.className = "soh-notebook";
  const rows = (data?.rows || []).filter(row => row.body === body?.id);
  const health = rows.filter(row => !row.instrument);
  const sensors = body?.instruments || [];
  const source = informationUrl(data?.sourceUrl);
  root.innerHTML = insightsHeader(model, {link, camera:false, bodies:false}) + `<div class="soh-page">
    ${body && body.available !== false ? link("", icon("arrow-left", 16) + "Back to " + esc(body.name), "soh-back", "?" + (body.kind === "satellite" ? "sat=" : "body=") + encodeURIComponent(body.id)) : link("", "Back to overview", "soh-back")}
    <div class="soh-heading"><div><p class="soh-eyebrow">${esc(body?.kind === "satellite" ? "Satellite" : "Ground system")} · ${esc(body?.group || "")}</p>
      <h1>${esc(body?.name || "Unknown body")}</h1><p>State of Health</p></div><span class="soh-badge">Recorded engineering data</span></div>
    ${body ? `<p class="soh-context">Latest readings and instrument calibration in the selected publication. Status labels and measurements are shown as recorded by the source.</p>
      <p class="soh-period">${esc(sohStamp(data.start))} – ${esc(sohStamp(data.end))}</p>
      ${body.available === false ? `<p class="soh-empty">No satellite track is included for ${esc(body.name)} in this publication. Instrument details come from the current constellation registry.</p>` : ""}
      ${model.period?.partial ? coverageNotice(model.period) : ""}
      <section class="soh-section" aria-labelledby="soh-health"><h2 id="soh-health">State of Health</h2>
        ${health.length ? `<div class="soh-grid-cards">${sohCards(health)}</div>` : `<p class="soh-empty">No state-of-health readings are available for ${esc(body.name)} in this selection.</p>`}
      </section>
      <section class="soh-section" aria-labelledby="soh-instruments"><h2 id="soh-instruments">Instruments & calibration</h2>
        ${sensors.length ? sensors.map(sensor => {
          const readings = rows.filter(row => row.instrument === sensor.code);
          return `<section class="soh-instrument"><h3>${esc(sensor.name || sensor.code)} <span>${esc(sensor.code)}</span></h3>
            ${sensor.description ? `<p>${esc(sensor.description)}</p>` : ""}
            ${readings.length ? `<div class="soh-grid-cards">${sohCards(readings)}</div>` : '<p class="soh-empty">No instrument or calibration readings are available in this selection.</p>'}
          </section>`;
        }).join("") : '<p class="soh-empty">No instruments are declared for this body.</p>'}
      </section>
      <footer>${source ? `<a href="${esc(source)}" target="_blank" rel="noopener noreferrer">Operational data source ${icon("arrow-up-right",14)}</a>` : ""}<span>Snapshot ${esc(model.snapshot)}</span></footer>`
      : '<p class="soh-empty">This body is not available in the selected publication.</p>'}
    </div><dialog></dialog>`;
  function showDialog(title, html) {
    const dialog = $("dialog");
    dialog.setAttribute("aria-label", title);
    dialog.innerHTML = `<div class="dialog-title"><h2>${esc(title)}</h2>${btn("close", "Close", "x")}</div>${html}`;
    $("#close").onclick = () => dialog.close();
    dialog.showModal();
  }
  $("#info").onclick = () => showDialog("About State of Health", `<p>These readings come from the same saved publication as the constellation overview. Each metric retains its reported unit and timestamp; calibration register readings remain associated with their instrument.</p><p>Missing readings do not establish a healthy or unhealthy state. Plotted points show recorded numeric samples.</p>${source ? `<p><a href="${esc(source)}" target="_blank" rel="noopener noreferrer">Operational data source ↗</a></p>` : ""}`);
  $("#fullscreen").onclick = () => document.fullscreenElement ? document.exitFullscreen() : root.requestFullscreen();
  if (model.publication) bindWeeks(model, showDialog);
  return bindHeader();
}
