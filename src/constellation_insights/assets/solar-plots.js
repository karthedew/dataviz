// The daily maximum and the probability bulletin have distinct issue times.
// Join them by valid UTC date; never carry a probability into the 27-day outlook.
function forecastWeek(days, forecast) {
  const weekday = new Intl.DateTimeFormat("en-US", { weekday: "short", timeZone: "UTC" });
  const chances = new Map(forecast.days.map(d => [d.date, d]));
  const cards = days.map(d => {
    const known = Number.isFinite(d.kp);
    const source = d.product === "3-day" ? "short" : "long";
    const values = chances.get(d.date);
    const probabilities = [["c", "C"], ["m", "M"], ["x", "X"], ["proton", "Proton"]]
      .filter(([key]) => Number.isFinite(values?.[key]))
      .map(([key, label]) => `${label} ${number(values[key])}%`).join(" · ");
    return `<li class="panel kp-day ${known ? source : "missing"}${d.kp >= 5 ? " storm-day" : ""}">
      <time datetime="${esc(d.date)}">${weekday.format(Date.parse(d.date))} · ${solarDate(d.date, true)}</time>
      <div class="kp-max">Max Kp <strong>${known ? number(d.kp) : "—"}</strong></div>
      <div class="kp-meter" aria-hidden="true">${known ? `<i style="width:${100 * d.kp / 9}%"></i>` : ""}</div>
      <small>${known ? (source === "short" ? "3-day forecast" : "27-day outlook") : "Unavailable"}${d.kp >= 5 ? " · Storm" : ""}</small>
      ${probabilities ? `<small>${probabilities}</small>` : ""}</li>`;
  }).join("");
  const issues = [...new Map(days.filter(d => d.issued).map(d => [d.product, d.issued]))]
    .map(([name, stamp]) => `${esc(name)} issued ${solarDate(stamp)} UTC`).join(" · ");
  return `<section class="kp-week" id="kp-week" aria-label="7-day Kp forecast">
    <div class="kp-title"><h2>7-day forecast <span>NOAA SWPC · UTC</span></h2>
      <span class="threshold">Storm threshold · Kp 5</span></div>
    <ol class="kp-days">${cards}</ol>
    <details><summary>Forecast sources &amp; issue times</summary>
      <p>Max Kp is the highest planetary index forecast for each UTC day, on a 0–9 scale. Kp 5 marks a minor geomagnetic storm. The first day overlaps observations.</p>
      <small>NOAA SWPC · <a href="https://services.swpc.noaa.gov/products/noaa-planetary-k-index.json" target="_blank" rel="noopener noreferrer">Measurements</a> · <a href="https://services.swpc.noaa.gov/text/3-day-forecast.txt" target="_blank" rel="noopener noreferrer">3-day forecast</a> · <a href="https://services.swpc.noaa.gov/text/27-day-outlook.txt" target="_blank" rel="noopener noreferrer">27-day outlook</a></small>
      <small>${issues}</small>
      ${forecast.issued ? `<small>Whole-Sun flare class and proton event probabilities issued ${solarDate(forecast.issued)} UTC.</small>` : ""}
    </details></section>`;
}

function planetaryKp({ observed, days, intervals = [], outlook = days.filter(d => d.product === "27-day"), start, end }) {
  const day = 86_400_000, bin = day / 8;
  const cutoff = Date.parse(end);
  const first = start ? Date.parse(start) : Math.floor(cutoff / day) * day - 7 * day;
  // Older snapshots only retained the daily peak of the three-day bulletin.
  const short = intervals.length ? intervals : days.filter(d => d.product === "3-day");
  const series = [
    ["measured", "Measured Kp", observed, bin],
    ["short", "3-day forecast", short, intervals.length ? bin : day],
    ["long", "27-day outlook", outlook, day],
  ];
  if (start) series.length = 1;
  const last = start ? cutoff : Math.max(first + 8 * day, ...days.concat(outlook).map(d => Date.parse(d.date) + day),
    ...intervals.map(d => Date.parse(d.time) + bin));
  const x = ms => 100 * (ms - first) / (last - first);
  const y = kp => 100 * kp / 9;
  const storms = ["Minor", "Moderate", "Strong", "Severe", "Extreme"];
  const scale = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9].map(k => {
    const label = k < 5 ? "" : `<span>G${k - 4} <em>${storms[k - 5]}</em></span>`;
    return `<div class="kp-gridline${label ? " kp-storm" : ""}" style="bottom:${y(k)}%"><b>${k}</b>${label}</div>`;
  }).join("");
  const legend = series.map(([key, title, values, width]) => `<span class="${key}">${title} · ${
    values.length ? (width === bin ? "3-hourly" : "daily max") : "unavailable"}</span>`).join("");
  const measurements = new Set(observed.map(r => Date.parse(r.time)));
  const pairedBins = new Set(intervals.map(r => Date.parse(r.time)).filter(t => measurements.has(t)));
  const pairedDays = new Set(short.filter(r => r.date && outlook.some(d => d.date === r.date)).map(r => r.date));
  const bars = series.map(([key, title, values, width]) => values.map(({time, date, kp}) => {
    const start = Date.parse(time ?? date);
    if (!Number.isFinite(kp) || start < first) return "";
    const stamp = width === day ? `${solarDate(date, true)} daily max` : `${solarDate(time)}–${dateLabel(start + width, "time")}`;
    const label = `${stamp} UTC · ${title} ${number(kp)}`;
    // Where the first forecast day overlaps measurements, retain both on the
    // same clock. A daily maximum is a cap, never eight identical readings.
    const paired = width === day ? pairedDays.has(date) : pairedBins.has(start);
    const span = paired ? width / 2 : width;
    const second = width === day ? key === "long" : key === "short";
    const left = x(paired && second ? start + span : start);
    return `<span class="kp-bar ${key}${width === day ? " daily" : ""}${left > 50 ? " kp-end" : ""}"
      tabindex="0" role="img" aria-label="${esc(label)}" style="height:${y(kp)}%;left:${left}%;width:${100 * span / (last - first)}%"></span>`;
  }).join("")).join("");
  const count = (last - first) / day;
  const dates = start ? Array.from({length: 7}, (_, i) =>
    `<span style="left:${i * 100 / 6}%">${dateLabel(first + (last - first) * i / 6, count < 6 ? "time" : "date")}</span>`).join("")
    : Array.from({length: count}, (_, i) => i % Math.ceil(count / 12) ? "" :
    `<span style="left:${x(first + (i + .5) * day)}%">${dateLabel(first + i * day, "date")}</span>`).join("");
  const latest = observed.at(-1);
  return `<section class="panel kp-history" aria-label="Planetary Kp">
    <div class="kp-heading"><h2>Planetary Kp</h2>
      <small>${latest ? `Latest measured <b>${number(latest.kp)}</b> · ${solarDate(latest.time)} UTC` : "No measured intervals"}</small>
      <button id="sd-sources">Sources ${icon("arrow-up-right", 13)}</button></div>
    <div class="kp-legend">${legend}</div>
    <div class="kp-scroll"><div class="kp-grid">
      ${bars}${scale}
      ${start ? "" : `<div class="kp-future" style="left:${x(cutoff)}%"><span>Now</span></div>`}
      <div class="kp-dates">${dates}</div>
    </div></div>
    <small>${start ? "Completed three-hour intervals in the selected range · UTC." : `Measurements are provisional. “Now” marks the Kp cutoff for this snapshot (${solarDate(end)} UTC).`} G1–G5 mark NOAA storm levels.</small>
  </section>`;
}

// GOES 0.1–0.8 nm classes are decades of peak irradiance, not total energy.
// The numeric suffix multiplies the class floor: M2.5 is 2.5 × 10⁻⁵ W/m².
const flareDecades = { A: -8, B: -7, C: -6, M: -5, X: -4 };

// All flare plots count the entire NOAA catalog by peak time, including
// flares without locations. The GOES flux sample and viewer filters are separate.
function solarFlareCounts({ start, end, events, coverage }) {
  const from = Date.parse(start), to = Date.parse(end);
  if (!Number.isFinite(from) || !Number.isFinite(to) || from >= to) return null;
  const day = 86_400_000;
  const first = Math.floor(from / day) * day;
  const empty = () => ({ A: 0, B: 0, C: 0, M: 0, X: 0, Other: 0 });
  const counts = empty();
  const days = [];
  for (let ms = first; ms < to; ms += day) {
    const covered = (coverage ?? [[from, to]]).reduce((n, [a, b]) =>
      n + Math.max(0, Math.min(to, ms + day, b) - Math.max(ms, from, a)), 0);
    days.push({
      ms, hours: covered / 3_600_000,
      counts: empty(), total: 0,
    });
  }
  const points = [];
  let total = 0;
  for (const event of events) {
    const peak = Date.parse(event.peak);
    if (!(peak >= from && peak < to)) continue;
    const bin = days[Math.floor((peak - first) / day)];
    const code = String(event.class).trim().toUpperCase();
    const key = /^[ABCMX](?:\d+(?:\.\d+)?)?$/.test(code) ? code[0] : "Other";
    const factor = Number(code.slice(1));
    if (key !== "Other" && factor > 0 && Number.isFinite(factor)) {
      const logFlux = flareDecades[key] + Math.log10(factor);
      points.push({ peak, code, key, logFlux, factor });
    }
    counts[key]++;
    bin.counts[key]++;
    bin.total++;
    total++;
  }
  const classes = Object.keys(counts).filter((k) => k !== "Other" || counts[k]);
  return { from, to, counts, classes, days, total, points };
}

function flareScatter({ from, to, counts, classes, points, total }) {
  const low = Math.min(-8, ...points.map(p => Math.floor(p.logFlux)));
  const high = Math.max(-3, ...points.map(p => Math.ceil(p.logFlux)));
  const y = log => 100 * (log - low) / (high - low);
  const unit = exponent => `10<sup>−${-exponent}</sup>`;
  const ticks = Object.entries(flareDecades).map(([key, exponent]) =>
    `<li class="sp-${key}" style="bottom:${y(exponent)}%"><span><b>${key}</b> ${unit(exponent)}</span></li>`).join("");
  const dots = points.map(({ peak, code, key, factor, logFlux }) => {
    const x = 100 * (peak - from) / (to - from);
    const time = `${dateLabel(peak, "date")} · ${dateLabel(peak, "time")} UTC`;
    const count = `${number(counts[key])} ${key}-class flare${counts[key] === 1 ? "" : "s"} ${to - from === 7 * 86400000 ? "this week" : "in range"}`;
    return `<button type="button" class="sp-dot sp-${key}${x > 50 ? " sp-end" : ""}" style="left:${x}%;bottom:${y(logFlux)}%"
      aria-label="${code}, ${time}, ${factor} × 10^${flareDecades[key]} W/m², ${count}">
      <span class="sp-tip" aria-hidden="true"><b>${code}</b> · ${factor} × ${unit(flareDecades[key])} W/m²<br>${time}<br>${count}</span></button>`;
  }).join("");
  const dates = Array.from({length: 5}, (_, i) => `<span>${dateLabel(from + (to - from) * i / 4, to - from < 2 * 86400000 ? "time" : "date")}</span>`).join("");
  const totals = classes.map(key => `<span class="sp-${key}">${key} <b>${number(counts[key])}</b></span>`).join("");
  return `<div class="sp-classes" aria-label="Counts by class">${totals}</div>
    <div class="sp-scatter" role="group" aria-label="Peak X-ray flux by UTC time, logarithmic scale">
      <ol class="sp-scale">${ticks}</ol>${dots}<div class="sp-ticks">${dates}</div>
    </div>
    <small>GOES · 0.1–0.8 nm peak flux (W/m²) · Each class step is 10×. Hover or tap for class counts.${total > points.length ? ` ${total - points.length} without a numeric flux class.` : ""}</small>`;
}

// In descending order the last rank of each tied peak is exactly N(≥F).
function cumulativeFlares(points) {
  const ordered = points.slice().sort((a, b) => b.logFlux - a.logFlux);
  const thresholds = [];
  for (const [i, {code, key, logFlux}] of ordered.entries()) {
    if (logFlux !== ordered[i + 1]?.logFlux) thresholds.push({code, key, logFlux, count: i + 1});
  }
  return thresholds.reverse();
}

// Least squares on log₁₀ N(≥F) = a − β log₁₀ F, one vote per distinct threshold.
function flarePowerLaw(thresholds) {
  const n = thresholds.length;
  if (n < 3) return null; // Two points always give a perfect line.
  const meanX = thresholds.reduce((sum, t) => sum + t.logFlux, 0) / n;
  const meanY = thresholds.reduce((sum, t) => sum + Math.log10(t.count), 0) / n;
  let xx = 0, xy = 0, yy = 0;
  for (const {logFlux, count} of thresholds) {
    const dx = logFlux - meanX, dy = Math.log10(count) - meanY;
    xx += dx * dx;
    xy += dx * dy;
    yy += dy * dy;
  }
  const beta = -xy / xx;
  return {beta, r2: xy * xy / (xx * yy), predict: x => meanY - beta * (x - meanX)};
}

// Bracket the data with 1, 2, 5 ticks, using decades alone for wider ranges.
function flareLogTicks(low, high) {
  const factors = high - low <= 2.5 ? [1, 2, 5] : [1];
  const ticks = [];
  for (let exponent = Math.floor(low); exponent <= Math.ceil(high); exponent++) {
    for (const factor of factors) ticks.push({exponent, factor, log: exponent + Math.log10(factor)});
  }
  const first = ticks.findLastIndex(t => t.log <= low);
  const last = ticks.findIndex(t => t.log >= high);
  return ticks.slice(first, Math.max(first + 1, last) + 1);
}

function flareThresholdPlot(points) {
  const thresholds = cumulativeFlares(points);
  const fit = flarePowerLaw(thresholds);
  const title = `<figcaption><h2>Cumulative flares above each peak flux</h2>
    ${fit ? `<span class="sp-fit">β = ${fit.beta.toFixed(2)} · R² = ${fit.r2.toFixed(2)}</span>` : ""}</figcaption>`;
  if (!thresholds.length) return title + "<small>No numeric peak fluxes in this interval.</small>";
  const low = thresholds[0].logFlux, high = thresholds.at(-1).logFlux;
  const fluxTicks = flareLogTicks(low, high);
  const countTicks = [1, 3, 10, 30, 100, 300];
  const limit = countTicks.at(-1);
  const x = log => 100 * (log - fluxTicks[0].log) / (fluxTicks.at(-1).log - fluxTicks[0].log);
  const y = log => 100 * (log / Math.log10(limit));
  const classes = fluxTicks.map(({exponent, factor, log}) => {
    const key = Object.keys(flareDecades).find(k => flareDecades[k] === exponent);
    const label = key ? key + factor : exponent > -4 ? "X" + factor * 10 ** (exponent + 4) : "A" + factor * 10 ** (exponent + 8);
    return `<span style="left:${x(log)}%">${label}</span>`;
  }).join("");
  const counts = countTicks.map(count =>
    `<div class="sp-count-tick" style="bottom:${y(Math.log10(count))}%"><span>${number(count)}</span></div>`).join("");
  const line = fit ? `<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
    <line x1="${x(low)}" y1="${100 - y(fit.predict(low))}" x2="${x(high)}" y2="${100 - y(fit.predict(high))}"/></svg>` : "";
  // Clip the display, not the counts or the fit, for unusually active periods.
  const dots = thresholds.filter(t => t.count <= limit).map(({code, key, logFlux, count}) => {
    const left = x(logFlux);
    const label = `≥ ${code} · ${number(count)} flare${count === 1 ? "" : "s"}`;
    return `<button type="button" class="sp-dot sp-${key}${left > 50 ? " sp-end" : ""}" style="left:${left}%;bottom:${y(Math.log10(count))}%" aria-label="${label}">
      <span class="sp-tip" aria-hidden="true">${label}</span></button>`;
  }).join("");
  return `${title}<div class="sp-axis-title">Flare count (log scale)</div>
    <div class="sp-scatter sp-thresholds" role="group" aria-label="Flares at or above each peak flux, logarithmic axes">
      ${counts}${line}${dots}<div class="sp-ticks">${classes}</div>
    </div>
    <div class="sp-axis-title">Peak flux ≥ (flare class)</div>
    <small>${points.length > limit ? `${number(points.length)} flares total. Counts above ${limit} are off scale. ` : ""}Each point counts flares at or above that peak flux. ${fit
      ? "Dashed line: power-law fit N(≥F) ∝ F<sup>−β</sup> on log–log axes."
      : "A fit needs at least three distinct peak fluxes."}</small>`;
}

function windPlot({start, step, speed = [], bz = []}) {
  const length = Math.max(speed.length, bz.length);
  const title = `<figcaption><h2>Speed and Bz · 10-minute means</h2><span>NOAA SWPC · L1</span></figcaption>`;
  if (!length) return title + "<small>No solar wind measurements in this snapshot.</small>";
  function trace(label, key, values) {
    const valid = values.filter(Number.isFinite);
    if (!valid.length) return `<small>${label} · No readings</small>`;
    const field = key === "bz";
    const extent = Math.max(1, Math.ceil(Math.max(...valid.map(Math.abs))));
    const low = field ? -extent : Math.floor(Math.min(...valid) / 10) * 10;
    const high = field ? extent : Math.max(low + 10, Math.ceil(extent / 10) * 10);
    let path = "";
    for (const [i, value] of values.entries()) {
      if (!Number.isFinite(value)) continue;
      const x = 1000 * (i + .5) / length;
      const y = 100 * (high - value) / (high - low);
      // Start a new stroke after a gap. A round-capped point shows an isolated bin.
      const move = !Number.isFinite(values[i - 1]);
      path += `${move ? "M" : "L"}${x.toFixed(2)} ${y.toFixed(2)}`;
      if (move && !Number.isFinite(values[i + 1])) path += "h0";
    }
    return `<div class="sw-trace sw-${key}"><b>${label}</b>
      <div class="sp-axis"><span>${high}</span><span>${(high + low) / 2}</span><span>${low}</span></div>
      <svg viewBox="0 0 1000 100" preserveAspectRatio="none" aria-hidden="true"><path d="${path}"/></svg></div>`;
  }
  const dates = Array.from({length: 8}, (_, i) =>
    `<span style="left:${100 * i / 7}%">${dateLabel(start + i * step * length / 7, step * length < 7 * 86400000 ? "time" : "date")}</span>`);
  return `${title}<output id="sw-readout"></output>
    <div id="sw-traces" role="slider" tabindex="0" aria-label="Inspect solar wind by UTC interval" aria-valuemin="0" aria-valuemax="${length - 1}">
      ${trace("Solar wind speed (km/s)", "speed", speed)}${trace("Bz · GSM (nT)", "bz", bz)}
      <i></i><div class="sp-ticks">${dates.join("")}</div>
    </div><small>Ten-minute UTC bins average available readings. Gaps mark missing data. Negative Bz points south.</small>`;
}

function mountSolarWind({start, step, speed = [], bz = []}) {
  const plot = $("#sw-traces");
  if (!plot) return;
  const length = Math.max(speed.length, bz.length);
  let index;
  function inspect(i) {
    index = Math.max(0, Math.min(length - 1, i));
    const show = (v, unit) => Number.isFinite(v) ? `${number(v)} ${unit}` : "—";
    const text = `${dateLabel(start + index * step)} UTC · Speed ${show(speed[index], "km/s")} · Bz ${show(bz[index], "nT")}`;
    $("#sw-readout").textContent = text;
    plot.setAttribute("aria-valuenow", index);
    plot.setAttribute("aria-valuetext", text);
    plot.querySelector("i").style.left = 100 * (index + .5) / length + "%";
  }
  plot.onpointermove = plot.onpointerdown = e => {
    const box = plot.getBoundingClientRect();
    inspect(Math.floor(length * (e.clientX - box.left) / box.width));
  };
  plot.onkeydown = e => {
    const next = {ArrowRight: index + 1, ArrowLeft: index - 1, Home: 0, End: length - 1}[e.key];
    if (next != null) { e.preventDefault(); inspect(next); }
  };
  inspect(Math.max(0, speed.findLastIndex(Number.isFinite), bz.findLastIndex(Number.isFinite)));
}

function solarPlots(data, wind) {
  const summary = data && solarFlareCounts(data);
  const windCard = wind ? `<figure class="panel sw-card">${windPlot(wind)}</figure>` : "";
  if (!summary) return windCard ? `<div class="solar-plots">${windCard}</div>` : "";
  const { from, to, classes, days, total } = summary;

  const ceiling = 2 * Math.ceil(Math.max(1, ...days.map((d) => d.total)) / 2);
  const columns = days.map((d, i) => {
    const active = classes.filter((key) => d.counts[key]);
    const parts = active.map((key) => `<div class="sp-${key}"
      style="height:${100 * d.counts[key] / d.total}%"></div>`).join("");
    const breakdown = active.map((k) => `${k} ${number(d.counts[k])}`).join(" · ");
    const date = dateLabel(d.ms, "date");
    const coverage = d.hours < 24 ? ` · ${number(d.hours)} h` : "";
    const detail = `${date} UTC${coverage} · ${!d.hours ? "No coverage" : breakdown || "No reported peaks"}`;
    const total = d.hours ? number(d.total) : "—";
    return `<div class="sp-day${i < days.length / 2 ? "" : " sp-end"}" role="img" tabindex="0"
      aria-label="${detail} · ${total} total">
      <div class="sp-stack${coverage ? " sp-partial" : ""}" style="height:${100 * d.total / ceiling}%">
        ${parts}<b>${total}</b>
      </div>
      <span class="sp-date">${date}${coverage ? "*" : ""}</span>
      <span class="sp-tip" aria-hidden="true">${detail}</span>
    </div>`;
  }).join("");
  const partial = days.some((d) => d.hours < 24);
  const stamp = (ms) => dateLabel(ms, "date") + " " + dateLabel(ms, "time");
  return `<div class="solar-plots">
    <figure class="panel">
      <figcaption><h2>Flares by class</h2><span>${number(total)} reported</span></figcaption>
      ${flareScatter(summary)}
    </figure>
    <figure class="panel">
      <figcaption><h2>Daily flare activity</h2><span>${stamp(from)} – ${stamp(to)} UTC</span></figcaption>
      <div class="sp-days${days.length > 8 ? " sp-many" : ""}">
        <div class="sp-axis" aria-hidden="true"><span>${ceiling}</span><span>${ceiling / 2}</span><span>0</span></div>
        ${columns}
      </div>
      <small>${partial ? "* Partial UTC day · " : ""}${days.some(d => !d.hours) ? "— No coverage · " : ""}Zero means no reported peaks in the catalog.</small>
    </figure>
    ${windCard}
    <figure class="panel">${flareThresholdPlot(summary.points)}</figure>
  </div>`;
}
