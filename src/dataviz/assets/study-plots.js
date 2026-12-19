// Additional notebook plots use the projected sample, independent of map controls.
function studyQuantile(sorted, fraction) {
  const index = fraction * (sorted.length - 1);
  const left = Math.floor(index);
  return sorted[left] + (sorted[Math.ceil(index)] - sorted[left]) * (index - left);
}

// Longitude shifts UTC by four minutes per degree for local mean solar time.
function studySolarHour(row) {
  if (!Number.isFinite(row.lon) || !Number.isFinite(row.time)) return NaN;
  const local = row.time + row.lon * 240000;
  return ((local % 86400000 + 86400000) % 86400000) / 3600000;
}

function studyPlots(model, { storm = false } = {}) {
  const { kind, rows = [] } = model;
  const fmt = new Intl.NumberFormat("en-US", { maximumFractionDigits: 1 }).format;
  const group = (labels, items, classify) => {
    const groups = labels.map((label) => ({ label, rows: [] }));
    for (const row of items) groups[classify(row)]?.rows.push(row);
    return groups;
  };
  const panel = (title, legend, plot, note) => `<section class="panel">
    <h3>${esc(title)}</h3><p>${esc(legend)}</p>
    <div class="cmp-plot">${plot}</div><p>${esc(note)}</p></section>`;

  function ranges(groups, title, axis, unit, note) {
    const summaries = groups.map(({ label, rows }) => {
      const values = rows.map((r) => r.value).filter(Number.isFinite).sort((a, b) => a - b);
      return { label, n: values.length, q: values.length ? [0.1, 0.5, 0.9].map((p) => studyQuantile(values, p)) : [] };
    });
    const ticks = summaries.flatMap((g) => g.q);
    if (!ticks.length) return "";
    const lo = Math.floor(Math.min(...ticks));
    const hi = Math.max(lo + 1, Math.ceil(Math.max(...ticks)));
    const position = (x) => ((x - lo) * 100) / (hi - lo);
    const body = summaries.map(({ label, n, q: [a, b, c] }) => {
      const text = n ? `P10 ${fmt(a)} · P50 ${fmt(b)} · P90 ${fmt(c)} ${unit}` : "No observations";
      return `<tr title="${esc(text)}"><th scope="row">${esc(label)}</th>
        <td><div class="cmp-axis" role="img" aria-label="${esc(text)}">
          ${n ? `<span style="left:${position(a)}%;width:${position(c) - position(a)}%"></span>
            <b style="left:${position(b)}%"></b>` : ""}
        </div></td><td>${n ? fmt(b) : "—"}</td><td>${number(n)}</td></tr>`;
    }).join("");
    return panel(title, `Median and 10th–90th percentiles · ${unit}`,
      `<table class="cmp-ranges" aria-label="${esc(title)}"><thead>
        <tr><th scope="col">${esc(axis)}</th><th scope="col"><div><span>${fmt(lo)}</span>
        <span>${fmt(hi)}</span></div></th><th scope="col">Median</th><th scope="col">n</th></tr>
      </thead><tbody>${body}</tbody></table>`, note);
  }

  function matrix(groups, columns, title, legend, axis, measure, note, signed = false) {
    const values = groups.map((g) => columns.map((_, i) => measure(g, i)));
    const limit = Math.max(0.01, ...values.flat().filter(Number.isFinite).map(Math.abs));
    const body = groups.map(({ label }, i) => {
      const cells = values[i].map((value, j) => {
        if (!Number.isFinite(value)) return '<td aria-label="No observations">—</td>';
        const color = signed ? (value < 0 ? "#69baff" : "#ff9969") : "var(--accent)";
        const tone = Math.sqrt(Math.abs(value) / limit) * 48;
        const text = signed && Math.abs(value) < 0.05 ? "0" : signed && value > 0 ? "+" + fmt(value) : fmt(value);
        return `<td style="--cmp-color:${color};--cmp-fill:${tone}%"
          title="${esc(label)} · ${esc(columns[j])} · ${text}">${text}</td>`;
      }).join("");
      return `<tr><th scope="row">${esc(label)}</th>${cells}</tr>`;
    }).join("");
    return panel(title, legend, `<table class="cmp-matrix" aria-label="${esc(title)}">
      <thead><tr><th scope="col">${esc(axis)}</th>${columns.map((s) =>
        `<th scope="col">${esc(s)}</th>`).join("")}</tr></thead><tbody>${body}</tbody></table>`, note);
  }

  const countBy = (index) => (g, i) => g.rows.filter((r) => index(r, g) === i).length;
  const hours = ["00–04", "04–08", "08–12", "12–16", "16–20", "20–24"];
  const hourBin = (r) => Math.floor(studySolarHour(r) / 4);
  const bands = (items) => group(["60–90° N", "30–60° N", "0–30° N", "0–30° S", "30–60° S", "60–90° S"],
    items, ({ lat }) => {
      if (!Number.isFinite(lat) || Math.abs(lat) > 90) return -1;
      const band = Math.min(2, Math.floor(Math.abs(lat) / 30));
      return lat >= 0 ? 2 - band : 3 + band;
    });
  const bin = (cuts) => (r) => cuts.filter((cut) => r.value >= cut).length;
  let scope = "Notebook sample · Independent of the minimum filter";
  let charts;
  if (storm || kind === "storm") {
    const cases = model.storms?.choices;
    if (!cases?.length) return "";
    const groups = cases.map(({ title, rows, start, end }) =>
      ({ label: title, rows, start: Date.parse(start), end: Date.parse(end) }));
    scope = "Saved storm windows · All regions, independent of replay time and flash tail";
    charts = ranges(groups, "Energy by storm region", "Region", "fJ",
      "GLM measures radiant energy received at the sensor. A flash can remain within a cloud.")
      + matrix(groups, ["1", "2", "3", "4", "5", "6"], "Flash timing within each window",
        "Flash counts · Six equal intervals from first to last", "Region",
        countBy((r, g) => Math.floor(6 * (r.time - g.start) / (g.end - g.start))),
        "Intervals follow each saved study window. The numbers include every flash in the region.");
  } else if (kind === "volcanology") {
    const sites = model.volcanology?.choices;
    if (!sites?.length) return "";
    scope = "Full range · 50 km around each summit, independent of replay controls";
    const groups = sites.map((s) => ({
      label: s.name,
      rows: s.earthquake,
      counts: [s.fire.length, s.earthquake.length, new Set(s.reports.map((r) => r.url)).size],
    }));
    charts = matrix(groups, ["Pixels", "Quakes", "Notices"], "Reports around each summit",
      "VIIRS thermal pixels, earthquakes and distinct USGS notices", "Summit",
      (s, i) => s.counts[i],
      "Search areas overlap. One event or regional bulletin can appear beside several summits.")
      + matrix(groups, ["0–5", "5–10", "10–25", "25–50"], "Epicenters by distance",
        "Earthquake counts · Surface distance from summit in km", "Summit",
        countBy((r) => [5, 10, 25].filter((k) => r.distance_km > k).length),
        "Each band includes its outer edge. Proximity alone cannot establish volcanic origin.");
  } else if (rows.length && kind === "weather") {
    const stations = new Map();
    for (const { label, value } of rows) {
      if (!stations.has(label)) stations.set(label, []);
      stations.get(label).push(value);
    }
    const baseline = new Map([...stations].map(([label, values]) =>
      [label, studyQuantile(values.sort((a, b) => a - b), 0.5)]));
    const groups = bands(rows);
    charts = ranges(groups, "Air temperature by latitude", "Latitude", "°C",
      "Each airport report has equal weight. Station density and reporting frequency vary by latitude.")
      + matrix(groups, hours, "Daily temperature cycle", "Difference from each airport’s median · °C",
        "Latitude", (g, i) => {
          const values = g.rows.filter((r) => hourBin(r) === i).map((r) => r.value - baseline.get(r.label));
          return values.length ? studyQuantile(values.sort((a, b) => a - b), 0.5) : null;
        }, "Hours use local mean solar time from longitude. Blue is cooler and orange warmer. Dashes mark gaps.", true);
  } else if (rows.length && kind === "fire") {
    const groups = bands(rows);
    charts = ranges(groups, "Radiative power by latitude", "Latitude", "MW",
      "Each six-hour sample retains the strongest VIIRS detection per 5° cell. Hotspots can include volcanic heat.")
      + matrix(groups, hours, "When VIIRS detected heat", "Sampled pixels by local mean solar hour", "Latitude",
        countBy(hourBin), "Overpass timing shapes this pattern. A zero means the sample contains no detections in that bin.");
  } else if (rows.length && kind === "lightning") {
    charts = ranges(group(hours, rows, hourBin), "Flash energy by solar hour", "Hour", "fJ",
      "Hours use local mean solar time from longitude. GLM measures radiant energy at the sensor.")
      + matrix(bands(rows), ["<10", "10–50", "50–100", "100–500", "≥500"], "Flash energy by latitude",
        "Flashes per energy band · fJ", "Latitude", countBy(bin([10, 50, 100, 500])),
        "Each 20-second window holds up to 110 sampled flashes. Counts depend on coverage and sampling.");
  } else if (rows.length && kind === "earthquake") {
    const withDepth = rows.filter((r) => Number.isFinite(r.depth_km));
    const groups = group(["<10", "10–30", "30–70", "70–150", "150–300", "≥300"], withDepth,
      (r) => [10, 30, 70, 150, 300].filter((cut) => r.depth_km >= cut).length);
    charts = (withDepth.length ? ranges(groups, "Magnitude by focal depth", "Depth (km)", "M",
      "The shallowest bin includes negative depths. Depth estimates can change after review.") : "")
      + matrix(bands(rows), ["<3", "3–3.5", "3.5–4", "4–4.5", "4.5–5", "≥5"], "Seismicity by latitude",
        "Earthquake counts by reported magnitude", "Latitude", countBy(bin([3, 3.5, 4, 4.5, 5])),
        "Magnitude bins include the lower edge. Magnitude scales and reporting coverage vary across regions.");
  }
  return charts ? `<section class="study-plots">${!storm && kind !== "lightning" && model.finding ? findingPlot(model.finding) : ""}<h2>Sample comparisons</h2>
    <p>${esc(scope)}</p><div class="cmp-grid">${charts}</div></section>` : "";
}

function findingPlot({question, answer, method, bars, unit}) {
  const extent = Math.max(...bars.map(([, value]) => Math.abs(value))) || 1;
  const signed = bars.some(([, value]) => value < 0);
  const baseline = signed ? 50 : 0;
  const plot = bars.map(([label, value]) => {
    const width = Math.abs(value) / extent * (100 - baseline);
    return `<div><span>${esc(label)}</span><i><b style="left:${value < 0 ? baseline - width : baseline}%;width:${width}%;background:${value < 0 ? "#e6ae76" : "#69c7c0"}"></b></i><strong>${number(value)}</strong></div>`;
  }).join("");
  return `<article class="panel finding"><div><small>FINDING</small><h2>${esc(question)}</h2>
    <strong>${esc(answer)}</strong><p>${esc(method)}</p></div>
    <div class="finding-bars"><small>${esc(unit)}</small>${plot}</div></article>`;
}

// Quantiles and the outlier screen use the same filtered observations as the map.
// Keep the calendar fixed so increasing the minimum exposes gaps, not shorter days.
function studyDiagnostics(model, sorted) {
  const { rows, source } = model;
  const unit = esc(source.unit);
  const fmt = new Intl.NumberFormat("en-US", { maximumSignificantDigits: 4 }).format;
  const day = 86400000;
  const first = Math.floor((model.period?.start ?? rows[0].time) / day);
  const last = model.period ? model.period.end - 1 : rows.at(-1).time;
  const span = Math.floor(last / day) - first + 1;
  const width = Math.ceil(span / 8);
  const groups = Array.from({ length: Math.ceil(span / width) }, (_, i) => ({
    time: (first + i * width) * day, values: [],
  }));
  // The ranking is descending. Traversing it backwards also sorts each time bin.
  const values = [];
  for (let i = sorted.length - 1; i >= 0; i--) {
    const { time, value } = sorted[i];
    values.push(value);
    groups[Math.floor((time / day - first) / width)].values.push(value);
  }
  const quartiles = (v) => [0.25, 0.5, 0.75].map((p) => studyQuantile(v, p));
  const populated = groups.filter((g) => g.values.length);
  if (!populated.length) return "";
  for (const g of populated) [g.low, g.median, g.high] = quartiles(g.values);
  const low = Math.min(...populated.map(g => g.low));
  const high = Math.max(...populated.map(g => g.high));
  const y = (v) => high > low ? 92 - (84 * (v - low)) / (high - low) : 50;
  const x = (i) => 100 * (i + 0.5) / groups.length;
  const delta = populated.at(-1).median - populated[0].median;
  const change = populated.length < 2 ? "One populated interval"
    : `${delta > 0 ? "+" : ""}${fmt(delta)} ${unit} from first to last populated interval`;
  let path = "";
  const bins = groups.map(({ values, time, low, median, high }, i) => {
    const date = dateLabel(time, "date");
    const n = values.length;
    if (n) path += `${groups[i - 1]?.values.length ? "L" : "M"}${x(i)} ${y(median)} `;
    const title = n
      ? `${date} UTC · ${number(n)} readings · Q1 ${fmt(low)} · median ${fmt(median)} · Q3 ${fmt(high)} ${unit}`
      : `${date} UTC · No selected readings`;
    return `<div title="${title}" role="img" aria-label="${title}">
        <b>${n ? fmt(median) : "—"}</b>
        <div class="median-range">${n ? `<span style="top:${y(high)}%;height:${y(low) - y(high)}%"></span>
          <i style="top:${y(median)}%"></i>` : ""}</div>
        <span>${date}</span><small>n = ${number(n)}</small>
      </div>`;
  }).join("");

  const [q1, q2, q3] = quartiles(values);
  const iqr = q3 - q1;
  const tail = (lower) => {
    const limit = lower ? q1 - 1.5 * iqr : q3 + 1.5 * iqr;
    const n = values.filter(v => lower ? v < limit : v > limit).length;
    const extreme = lower ? sorted.at(-1) : sorted[0];
    const inspect = n
      ? `<button type="button" data-extreme="${extreme.id}" title="${esc(extreme.label)} · ${dateLabel(extreme.time)} UTC">
          Inspect ${lower ? "lowest" : "highest"} · ${fmt(extreme.value)} ${unit} ${icon("arrow-up-right", 13)}</button>`
      : "";
    return `<div><strong>${number(n)}</strong> ${lower ? "below" : "above"} ${fmt(limit)} ${unit} ${inspect}</div>`;
  };
  const flags = values.length < 4 ? "Select at least four readings to screen for outliers."
    : !iqr ? "The middle half has zero spread. Outlier screening is unavailable."
    : tail(true) + tail(false);

  return `<h2>Selected observations</h2><p>${number(values.length)} of ${number(rows.length)} readings · ${esc(source.variable)} (${unit})</p>
    <div class="cmp-grid">
      <section class="panel"><h3>${width === 1 ? "Daily" : width + "-day"} medians · UTC</h3><p>${change}</p>
        <div class="cmp-plot">
          <div class="median-trend" style="--bins:${groups.length}">
            <svg aria-hidden="true" viewBox="0 0 100 100" preserveAspectRatio="none">
              <path d="${path}" fill="none" stroke="var(--accent)" stroke-width="1.5" vector-effect="non-scaling-stroke"/>
            </svg>${bins}
          </div>
        </div>
        <p>Bars span the middle 50%. Gaps mark empty intervals. Partial days and changing coverage can shift medians.</p>
      </section>
      <section class="panel"><h3>Potential outliers</h3><p>Beyond 1.5 × the interquartile range from either quartile</p>
        <div class="cmp-plot">
          <div class="quartile-values">${["Q1", "Median", "Q3"].map((label, i) =>
            `<span>${label}<strong>${fmt([q1, q2, q3][i])} ${unit}</strong></span>`).join("")}</div>
          <div class="outlier-counts">${flags}</div>
        </div>
        <p>Quartiles pool the current selection. Skewed data and differences between locations can flag valid extremes.</p>
      </section>
    </div>`;
}
