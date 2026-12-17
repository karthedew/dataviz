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
  let scope = "Weekly notebook sample · Independent of the minimum filter";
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
    scope = "Full week · 50 km around each summit, independent of replay controls";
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
      + matrix(groups, hours, "Daily temperature cycle", "Median difference from each airport’s weekly median · °C",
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
  return charts ? `<section class="study-plots"><h2>Sample comparisons</h2>
    <p>${esc(scope)}</p><div class="cmp-grid">${charts}</div></section>` : "";
}
