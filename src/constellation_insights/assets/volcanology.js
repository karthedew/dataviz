// The same timeSlice/afterTime functions drive the atlas and this detail view.
// The report panel shows the most recent publication as of the cursor, even
// when a shorter window is used for thermal pixels and earthquakes.
const volcanoLayers = [
  {
    key: "fire",
    label: "Thermal",
    tone: "#ffac66",
    glyph: "flame",
    symbol: "diamond",
  },
  {
    key: "earthquake",
    label: "Quakes",
    tone: "#66dfbf",
    glyph: "activity",
    symbol: "ring",
  },
  { key: "reports", label: "USGS", tone: "#e2c28d", glyph: "file-text" },
];

function localActivity(site, radius) {
  return volcanoLayers.map((layer) => ({
    ...layer,
    rows:
      layer.key === "reports"
        ? site.reports
        : site[layer.key].filter((row) => row.distance_km <= radius),
  }));
}
function highestReading(rows) {
  return rows.reduce((peak, r) => (!peak || r.value > peak.value ? r : peak), null);
}
// One overpass can contain hundreds of thermal pixels at exactly the same
// time. Seek to the acquisition and describe its peak, not a random pixel.
function trackTarget(layer, ms, tolerance) {
  const rows = layer.rows;
  const i = afterTime(rows, ms);
  let match = rows[i - 1];
  if (!match || (rows[i] && rows[i].time - ms < ms - match.time)) match = rows[i];
  if (!match || Math.abs(match.time - ms) > tolerance) return;
  if (layer.key !== "fire") return match;
  const pass = rows.slice(afterTime(rows, match.time - 1), afterTime(rows, match.time));
  return { ...highestReading(pass), pixels: pass.length };
}
function volcanoFrame(layers, time, hours) {
  const observations = layers.slice(0, 2).map((layer) => {
    const active = timeSlice(layer, time, hours);
    return { layer, active, peak: highestReading(active) };
  });
  const reports = layers[2].rows;
  const issued = afterTime(reports, time);
  return { observations, issued, report: reports[issued - 1] };
}
function volcanoHours(layer, start, end) {
  const bins = Array(Math.ceil((end - start) / 3600000)).fill(0);
  for (const row of layer.rows) {
    if (row.time < start || row.time > end) continue;
    const bin = Math.min(bins.length - 1, Math.floor((row.time - start) / 3600000));
    bins[bin] = layer.key === "fire" ? Math.max(bins[bin], row.value) : bins[bin] + 1;
  }
  return bins;
}
function volcanoTerrainLink({ id, lat, lon }, link) {
  if (!link || !Number.isFinite(lat) || !Number.isFinite(lon)) return "";
  const { km = 9, tilt = 68, heading = 0 } = terrainViews[id] ?? {};
  return link(
    "",
    icon("mountain", 16) + "View in 3D",
    "v-terrain",
    `?lat=${lat}&amp;lon=${lon}&amp;height_km=${km}&amp;tilt=${tilt}&amp;heading=${heading}`,
  );
}
function volcanoLayout(spec) {
  if (!spec)
    return `<section class="missing-volcano"><h2>Volcanology</h2><p>This snapshot predates the volcano catalog. Run <code>uv run constellation-insights ingest</code> and restart the atlas to load the bundled observations.</p></section>`;
  const span = spec.end - spec.start, hours = span / 3600000;
  const windows = [6, 12, 24, 48, 168].filter(h => h < hours);
  const ticks = Math.min(7, Math.max(4, Math.ceil(hours / 24)));
  return `<div class="study-heading summit-heading">
    <div class="summit-picker"><select id="volcano" aria-label="Volcano">${spec.choices.map((site) => `<option value="${esc(site.id)}">${esc(site.name)}</option>`).join("")}</select><span id="volcano-region"></span></div>
  </div>
  <div class="dashboard-core">
    <div id="scene"><div id="tiles"></div>
      <div class="volcano-map-controls">
        <label>${icon("crosshair", 15)}Radius<select id="radius" aria-label="Radius from summit">${[5, 10, 25, 50].map((r) => `<option value="${r}">${r} km</option>`).join("")}</select></label>
        <span id="v-terrain"></span>
      </div>
      <div class="tools"><div class="panel">${btn("plus", "Zoom in", "plus")}${btn("minus", "Zoom out", "minus")}</div>
      <div class="panel">${btn("reset", "Center on volcano", "focus")}</div></div>
    </div>
    <aside class="panel volcano-rail">
      <div class="volcano-section">
        <div class="v-section-title"><h2>Observations</h2><select id="v-hours" aria-label="Trailing window">${windows.map(h => `<option value="${h}">Past ${h} hours</option>`).join("")}<option value="${hours}">Full range</option></select></div>
        <div class="v-readings">${volcanoLayers
          .slice(0, 2)
          .map(
            ({ key, tone, label, glyph }) => `
          <button id="v-${key}" style="--tone:${tone}" title="Inspect ${label.toLowerCase()} in this window"><span>${icon(glyph, 16)}<span></span></span><strong></strong><small></small></button>`,
          )
          .join("")}</div>
        <p class="v-note">Proximity alone doesn’t establish a volcanic cause.</p>
      </div>
      <section class="v-reports">
        <div class="v-section-title"><h2>USGS reports</h2><button id="v-archive"></button></div>
        <div id="v-report"></div>
        <div class="v-report-nav">
          ${btn("prev-report", "Previous USGS report", "chevron-left")}
          <span id="v-report-count"></span>
          ${btn("next-report", "Next USGS report", "chevron-right")}
        </div>
      </section>
    </aside>
  </div>
  <section class="panel volcano-player">
    <div class="v-transport">
      <div class="v-date"></div>
      <div class="v-clock"><strong id="v-time"></strong> UTC</div>
      <div class="playback">
        ${btn("restart", "Restart replay", "rotate-ccw")}
        ${btn("play", "Play volcano replay", "play")}
        <select id="speed" aria-label="Playback speed">${[0.25, 1, 2, 4, 8, 12].map((h) => `<option value="${h}" ${h === 2 ? "selected" : ""}>${h < 1 ? "15 min" : h + " h"}/s</option>`).join("")}</select>
      </div>
    </div>
    <div class="v-chart">
      <div class="v-layer-buttons">${volcanoLayers.map((l) => `<button role="switch" aria-checked="true" data-v-layer="${l.key}" style="--tone:${l.tone}" aria-label="${l.label} layer">${icon(l.glyph, 14)} ${l.label}<small></small></button>`).join("")}</div>
      <div class="v-plot">
        <div id="v-events"></div>
        <div id="v-tail"></div>
        <div id="v-cursor"></div>
        <input type="range" min="0" max="${spec.end - spec.start}" step="1" id="v-seek" aria-label="Volcano replay time">
        <output id="v-hover" hidden></output>
        <div class="dates">${Array.from({ length: ticks + 1 }, (_, i) => `<span style="left:${(100 * i) / ticks}%">${dateLabel(spec.start + span * i / ticks, hours < 48 ? "time" : "date")}</span>`).join("")}</div>
      </div>
    </div>
  </section>`;
}

function mountVolcano(spec, { showDialog, coordinates, query, link }) {
  const { start, end } = spec;
  const span = end - start;
  const slider = $("#v-seek");
  const picker = $("#volcano");
  const hidden = new Set();
  const markers = new WeakMap();
  let site =
    spec.choices.find((s) => s.id === query.get("volcano")) ||
    spec.choices.find((s) => s.id === spec.initial);
  let radius = [5, 10, 25, 50].includes(+query.get("radius")) ? +query.get("radius") : spec.radius;
  let hours = spec.hours,
    layers,
    time,
    animation,
    last,
    frame;
  const stamp = (ms) => `${dayLabel(ms)} · ${new Date(ms).toISOString().slice(11, 19)} UTC`;
  const fraction = (ms) => (ms - start) / span;
  const external = (url, label) =>
    url?.startsWith("https://")
      ? `<a class="v-external" href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(label)} ${icon("arrow-up-right", 14)}</a>`
      : "";
  const map = createTiles($("#tiles"), {
    lat: site.lat,
    lon: site.lon,
    time: start,
    zoom: 9,
    texture: textures.day,
    onSelect: inspect,
  });
  const geography = typeof createGeography === "function" && createGeography({ scene: $("#scene") });
  if (geography) geography.bind(map);
  function fit() {
    if (geography) geography.clear();
    map.setRegion(site.lat, site.lon, radius, site.name);
  }
  function jump(ms) {
    pause();
    time = clamp(ms, start, end);
    render();
  }
  function inspect({ row, layer }) {
    pause();
    const thermal = layer.key === "fire";
    showDialog(
      thermal ? "Thermal detection" : "Earthquake",
      `
      <h3>${esc(site.name)} · ${row.distance_km.toFixed(2)} km from summit</h3>
      <div class="metric" style="color:${layer.tone}">${thermal ? number(row.value) + " <small>MW</small>" : "M " + number(row.value)}</div>
      <p>${esc(row.label)}<br>${stamp(row.time)}<br>${coordinates(row.lat, row.lon)}${row.depth_km != null ? ` · Depth ${number(row.depth_km)} km` : ""}</p>
      <p>${thermal ? "VIIRS measures radiative power in a satellite pixel. Heat may come from lava, vegetation fires or another source." : "Epicentral distance is measured at the surface. Nearby earthquakes can have other causes."}</p>
      <button class="focus" id="jump-to-event">${icon("clock-3", 15)}Replay from here</button> ${external(row.url, "USGS event")}`,
    );
    $("#jump-to-event").onclick = () => {
      $("dialog").close();
      jump(row.time);
      play();
    };
  }
  function browse(layer, rows) {
    pause();
    const reports = layer.key === "reports",
      thermal = layer.key === "fire";
    const list = [...rows].sort((a, b) => b.time - a.time || (reports ? 0 : b.value - a.value));
    const title = reports ? "USGS reports" : thermal ? "Thermal detections" : "Earthquakes";
    showDialog(
      title,
      `<p>${esc(site.name)} · ${reports ? "Publication times in range" : `Within ${radius} km · Past ${number(hours)} hours`}</p>
      <div class="v-list">${
        list
          .map(
            (r, i) => `
        <article><button data-v-jump="${i}" title="Show this time on the map">
          <small>${stamp(r.time)}</small>
          <strong style="color:${layer.tone}">${reports ? esc(r.title) : thermal ? number(r.value) + " MW" : "M " + number(r.value)} ${icon("arrow-right", 14)}</strong></button>
        ${reports ? `<p>${esc(r.summary)}</p><small>${esc(site.observatory || "USGS")} · ${r.scope === "regional" ? "Regional · " : ""}${esc(r.type)}</small> &nbsp; ${external(r.url, "USGS notice")}` : `<p>${esc(r.label)} · ${r.distance_km.toFixed(2)} km from summit</p>`}</article>`,
          )
          .join("") || "<p>No matching records.</p>"
      }</div>`,
    );
    $(".v-list").onclick = (e) => {
      const target = e.target.closest("[data-v-jump]");
      if (!target) return;
      const row = list[+target.dataset.vJump];
      $("dialog").close();
      jump(row.time);
      if (!reports) map.setView(row.lat, row.lon, Math.max(12, map.getZoom()));
    };
  }
  function timeline() {
    const output = $("#v-events");
    output.innerHTML = layers
      .map((layer) => {
        const { rows, key, tone } = layer;
        const control = $(`[data-v-layer="${key}"]`);
        control.querySelector("small").textContent = number(rows.length);
        control.title = `${rows.length} in range · Toggle ${layer.label}`;
        control.setAttribute("aria-checked", String(!hidden.has(key)));
        let marks;
        if (key === "reports") {
          marks = rows.map((r) => `<i style="left:${fraction(r.time) * 100}%"></i>`).join("");
        } else {
          const bins = volcanoHours(layer, start, end);
          const high = Math.max(1, ...bins);
          marks = bins
            .map(
              (n) => `<span style="height:${n ? Math.max(12, 100 * Math.sqrt(n / high)) : 0}%"></span>`,
            )
            .join("");
        }
        return `<div class="v-track ${key} ${hidden.has(key) ? "off" : ""}" style="--tone:${tone}">${marks}</div>`;
      })
      .join("");
  }
  function reportPanel() {
    const { issued, report } = frame;
    const count = site.reports.length;
    const off = hidden.has("reports");
    $("#v-archive").innerHTML = `All ${count} ${icon("list", 14)}`;
    $("#v-archive").disabled = !count || off;
    $("#prev-report").disabled = off || issued <= 1;
    $("#next-report").disabled = off || issued >= count;
    $("#v-report-count").textContent = off ? "Hidden" : `${issued} of ${count} issued`;
    const fallback = !spec.fullCoverage
      ? "Report coverage is incomplete for this snapshot."
      : count
        ? "No USGS report issued yet in this range."
        : "No USGS report for this site in the selected range.";
    $("#v-report").innerHTML = off
      ? "<p>USGS layer hidden.</p>"
      : report
        ? `
      <div class="v-issued">${icon("file-text", 14)}${dateLabel(report.time)} UTC</div>
      <strong>${esc(report.title)}</strong>
      <p>${esc(report.summary)}</p>
      <div class="v-report-links"><button id="v-read">Details ${icon("arrow-right", 13)}</button> ${external(report.url, "USGS")}</div>`
        : `<p>${fallback}</p>`;
    if ($("#v-read")) $("#v-read").onclick = () => browse(layers[2], [report]);
  }
  function render() {
    map.setTime?.(time);
    const pct = fraction(time) * 100;
    const width = Math.min(pct, (100 * hours * 3600000) / span);
    slider.value = time - start;
    slider.setAttribute("aria-valuetext", stamp(time));
    $("#v-cursor").style.left = pct + "%";
    $("#v-tail").style.cssText = `left:${pct - width}%;width:${width}%`;
    $("#v-events").style.setProperty("--at", pct + "%");
    $(".v-date").textContent = dayLabel(time) + ", " + new Date(time).getUTCFullYear();
    $("#v-time").textContent = new Date(time).toISOString().slice(11, 19);
    const previous = frame;
    frame = volcanoFrame(layers, time, hours);
    if (!previous || previous.issued !== frame.issued) reportPanel();
    const points = [];
    for (const { active, layer, peak } of frame.observations) {
      const { key, tone, symbol } = layer,
        thermal = key === "fire",
        off = hidden.has(key);
      const card = $("#v-" + key);
      if (!previous || previous.observations.find((o) => o.layer.key === key)?.active !== active) {
        card.disabled = off || !active.length;
        card.querySelector("span span").textContent = thermal ? "Thermal pixels" : "Quakes";
        card.querySelector("strong").textContent = off ? "Off" : number(active.length);
        card.querySelector("small").textContent = off
          ? "Layer hidden"
          : !peak
            ? "No samples"
            : thermal
              ? `Peak ${number(peak.value)} MW`
              : `Max M ${number(peak.value)}`;
        card.onclick = () => browse(layer, active);
      }
      if (off) continue;
      for (const row of active) {
        let point = markers.get(row);
        if (!point) {
          const strength = thermal
            ? Math.min(1, Math.log1p(row.value) / 8)
            : clamp((row.value + 1) / 5, 0, 1);
          point = {
            id: { row, layer: { key, tone } },
            lat: row.lat,
            lon: row.lon,
            color: thermal
              ? strength > 0.7
                ? "#fff2a6"
                : strength > 0.45
                  ? "#ffc04a"
                  : "#ff8841"
              : tone,
            symbol,
            radius: (thermal ? 2.6 : 3.8) + 3 * strength,
            label: `${thermal ? number(row.value) + " MW" : "M " + number(row.value)} · ${stamp(row.time)}\n${row.label}`,
          };
          markers.set(row, point);
        }
        point.opacity = 1 - (0.6 * (time - row.time)) / (hours * 3600000);
        points.push(point);
      }
    }
    map.draw(points);
  }
  function configure(initial) {
    setAnalysisParameter("volcano", site.id);
    setAnalysisParameter("radius", radius);
    picker.value = site.id;
    $("#radius").value = radius;
    $("#v-hours").value = hours;
    $("#volcano-region").textContent = site.region || "";
    $("#v-terrain").innerHTML = volcanoTerrainLink(site, link);
    layers = localActivity(site, radius);
    frame = undefined;
    if (initial) {
      const requested = Number(query.get("t"));
      time =
        requested >= start && requested <= end
          ? requested
          : hours * 3600000 === span ? end : (highestReading(layers[0].rows)?.time ?? site.reports.at(-1)?.time ?? end);
    }
    fit();
    timeline();
    render();
  }
  function pause() {
    cancelAnimationFrame(animation);
    last = null;
    $("#play").innerHTML = icon("play");
    $("#play").title = "Play volcano replay";
    $("#play").setAttribute("aria-label", $("#play").title);
  }
  function tick(now) {
    if (last === null) return;
    const delta = Math.max(0, Math.min(200, now - last));
    time = Math.min(end, time + delta * Number($("#speed").value) * 3600);
    last = now;
    render();
    if (time >= end) pause();
    else animation = requestAnimationFrame(tick);
  }
  function play() {
    if (time >= end) time = start;
    last = performance.now();
    $("#play").innerHTML = icon("pause");
    $("#play").title = "Pause volcano replay";
    $("#play").setAttribute("aria-label", $("#play").title);
    animation = requestAnimationFrame(tick);
  }
  $("#play").onclick = () => (last == null ? play() : pause());
  $("#restart").onclick = () => jump(start);
  $("#plus").onclick = () => map.zoomBy(1);
  $("#minus").onclick = () => map.zoomBy(-1);
  $("#reset").onclick = fit;
  $("#v-archive").onclick = () => browse(layers[2], site.reports);
  $("#prev-report").onclick = () => jump(site.reports[frame.issued - 2].time);
  $("#next-report").onclick = () => jump(site.reports[frame.issued].time);
  picker.onchange = () => {
    site = spec.choices.find((s) => s.id === picker.value);
    configure(false);
  };
  $("#radius").onchange = (e) => {
    radius = Number(e.target.value);
    configure(false);
  };
  $("#v-hours").onchange = (e) => {
    hours = Number(e.target.value);
    render();
  };
  for (const b of document.querySelectorAll("[data-v-layer]")) {
    b.onclick = () => {
      const key = b.dataset.vLayer;
      if (hidden.has(key)) hidden.delete(key);
      else hidden.add(key);
      frame = undefined;
      timeline();
      render();
    };
  }
  slider.oninput = () => jump(start + Number(slider.value));
  slider.onkeydown = (e) => {
    if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(e.key)) return;
    e.preventDefault();
    const direction = ["ArrowRight", "ArrowUp"].includes(e.key) ? 1 : -1;
    jump(time + direction * (e.shiftKey ? 24 : 1) * 3600000);
  };
  function cursor(e) {
    const rect = slider.getBoundingClientRect();
    const ratio = clamp((e.clientX - rect.left) / rect.width, 0, 1);
    const layer = layers[clamp(Math.floor(((e.clientY - rect.top) * 3) / rect.height), 0, 2)];
    const ms = start + ratio * span;
    let match;
    if (!hidden.has(layer.key)) {
      match = trackTarget(layer, ms, (7 * span) / rect.width);
    }
    const tip = $("#v-hover");
    tip.hidden = false;
    tip.textContent = match
      ? `${dateLabel(match.time)} UTC · ${match.title || (layer.key === "fire" ? number(match.pixels) + " pixels · Peak " + number(match.value) + " MW" : "M " + number(match.value))}`
      : `${dateLabel(ms)} UTC`;
    tip.style.left =
      clamp(ratio * rect.width - tip.offsetWidth / 2, 0, rect.width - tip.offsetWidth) + "px";
    return match?.time ?? ms;
  }
  slider.onpointermove = cursor;
  slider.onpointerleave = () => ($("#v-hover").hidden = true);
  slider.onclick = (e) => {
    if (e.detail) jump(cursor(e));
  };
  configure(true);
  if (query.get("play") === "1") {
    if (!query.has("t")) time = start;
    play();
  }
  return () => {
    cancelAnimationFrame(animation);
    if (geography) geography.destroy();
    map.destroy();
  };
}
