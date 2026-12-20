// The storm sample is continuous. Its clock uses real seconds (1× = wall time).
const minute = 60_000;
function flashWindow(storm, now, tail) {
  const active = timeSlice(storm, now, tail / 60);
  const lastMinute = storm.stop - afterTime(storm.rows, now - minute);
  return { active, lastMinute };
}
function minuteCounts(storm) {
  const bins = Array(Math.ceil((storm.end - storm.start) / minute)).fill(0);
  for (const r of storm.rows) bins[Math.floor((r.time - storm.start) / minute)]++;
  return bins;
}
const flashDuration = 1200;

function createStormClock(speed = 60) {
  const clock = createEventClock(speed, flashDuration);
  const choose = clock.choose;
  clock.choose = (storm, now) => choose(storm, now, storm.start + (storm.end - storm.start) / 4);
  clock.style = (row, tail) => flashStyle(clock.time - row.time, tail, clock.displayAge(row));
  return clock;
}

function flashStyle(age, tail, displayAge = Infinity) {
  const fraction = age / (minute * tail);
  const t = clamp(displayAge / flashDuration, 0, 1);
  const pulse = 1 - t * t * (3 - 2 * t);
  return {
    color:
      age < 3000
        ? "#fffef3"
        : fraction < 0.12
          ? "#ffe489"
          : fraction < 0.4
            ? "#f7ab66"
            : fraction < 0.7
              ? "#ed838e"
              : "#ccaff7",
    radius: 3.7 - fraction * 0.9 + 1.8 * pulse,
    opacity: 1 - 0.5 * fraction,
    pulse,
  };
}
function stormSources(archive, products = []) {
  const sources = [{ key: "", title: "Saved regions", spec: archive }];
  for (const product of products)
    if (product.kind === "storms" && product.storms?.choices.length)
      sources.push({ key: product.key, title: productTitle(product), spec: product.storms });
  return sources;
}

function stormSelection(sources, productKey, stormId) {
  const source = sources.find((s) => s.key === productKey) || sources[0];
  const { choices, initial } = source.spec;
  const choice =
    choices.find((c) => c.id === stormId) || choices.find((c) => c.id === initial) || choices[0];
  return { source, choice };
}

function stormLayout(sources, { explorer = "" } = {}) {
  return `<div class="dashboard-core">
    <div id="scene"><div id="tiles"></div>
      ${explorer ? btn("open", "Show lightning explorer", "panel-right-open", "panel") : ""}
      <div class="tools"><div class="panel">${btn("plus", "Zoom in", "plus")}${btn("minus", "Zoom out", "minus")}</div>
      <div class="panel">${btn("reset", "Fit storm to map", "focus")}</div></div>
      <div class="storm-location">${icon("map-pin", 15)}<span id="location"></span></div>
    </div>
    <aside ${explorer ? 'id="panel" aria-label="Lightning explorer"' : ""} class="panel storm-controls">
      ${explorer}${explorer ? '<div class="storm-body"><h3>Storm replay</h3>' : ""}
      <div class="storm-picker">
        ${sources.length > 1
          ? `<label for="storm-source">Replay source</label>
            <select id="storm-source">${sources.map((s) => `<option value="${esc(s.key)}">${esc(s.title)}</option>`).join("")}</select>`
          : ""}
        <label for="region">Storm region</label>
        <select id="region"></select>
      </div>
      <div class="flash-stats">
        <div><small>In tail</small><strong id="mapped"></strong></div>
        <div><small>Last minute</small><strong id="rate"></strong></div>
        <div><small>Total</small><strong id="total"></strong></div>
      </div>
      <div class="tail-choices"><div>Flash tail</div>
        <div class="tabs" role="group" aria-label="Flash tail">${[1, 5, 15, 60].map((v) => `<button data-minutes="${v}" title="Keep each flash for ${v} minute${v === 1 ? "" : "s"}">${v}m</button>`).join("")}</div>
        <div class="age"><span>New</span><div></div><span id="oldest"></span></div>
      </div>
      <section class="ranked"><h3>Latest flashes <small>Energy · fJ</small></h3><div id="latest"></div></section>
      <p class="note">Dots mark optical flash centers. GLM detects both in-cloud and cloud-to-ground lightning.</p>
      ${explorer ? "</div>" : ""}
    </aside>
  </div>
  <section class="panel" id="storm-player">
    <div class="player-buttons">
      <div class="playback">
        ${btn("restart", "Restart storm replay", "rotate-ccw")}
        ${btn("play", "Play storm replay", "play")}
        <select id="speed" aria-label="Playback speed">${[1, 5, 15, 30, 60, 120, 240].map((s) => `<option value="${s}">${s}×</option>`).join("")}</select>
      </div>
      <div class="stamp"><div id="clock"></div><small>UTC</small></div>
    </div>
    <div class="minute-chart">
      <div class="chart-key"><span>${icon("chart-no-axes-column", 14)}Flashes per minute</span><span id="high-rate"></span></div>
      <div class="scrub">
        <div id="activity"></div><div id="tail-range"></div>
        <input type="range" id="time" aria-label="Storm replay time" min="0" step="1">
        <div class="dates" id="minutes"></div>
      </div>
    </div>
  </section>`;
}

function mountStorm(sources, { showDialog, coordinates, query, observations = false }) {
  const { source, choice: initial } = stormSelection(sources, query.get("product"), query.get("storm"));
  const clock = createStormClock(source.spec.speed);
  let storm,
    animation,
    tail = source.spec.tail;
  const getClock = (ms, precise = false) => new Date(ms).toISOString().slice(11, precise ? 23 : 19);
  const slider = $("#time"),
    sourcePicker = $("#storm-source"),
    picker = $("#region");
  const map = createTiles($("#tiles"), {
    lat: initial.center[0],
    lon: initial.center[1],
    time: initial.start,
    zoom: 8,
    texture: textures.day,
    onSelect: inspect,
  });
  const geography = typeof createGeography === "function" && createGeography({ scene: $("#scene") });
  if (geography) geography.bind(map);
  function fit() {
    if (geography) geography.clear();
    const lats = storm.rows.map((r) => r.lat),
      lons = storm.rows.map((r) => r.lon);
    map.fitBounds(
      [
        [Math.min(...lats), Math.min(...lons)],
        [Math.max(...lats), Math.max(...lons)],
      ],
      { paddingTopLeft: [22, 44], paddingBottomRight: [56, 50], maxZoom: 12, animate: false },
    );
  }
  function inspect(id) {
    setPlay(false);
    const row = storm.rows[id];
    showDialog(
      "Lightning flash",
      `<h3>${esc(storm.title)} · ${esc(row.label)}</h3>
      <div class="metric">${number(row.value)} <small>fJ</small></div>
      <p>Radiant energy measured at the sensor</p>
      <p>First event · ${dateLabel(row.time, "date")} · ${getClock(row.time, true)} UTC<br>
      Optical center · ${coordinates(row.lat, row.lon)}</p>
      <button class="focus" id="seek-flash">${icon("clock-3", 15)}Show at first event</button>`,
    );
    $("#seek-flash").onclick = () => {
      $("dialog").close();
      seek(row.time);
    };
  }
  function render() {
    const time = clock.time;
    map.setTime?.(time);
    const { active, lastMinute } = flashWindow(storm, time, tail);
    const points = active.map((row) => {
      Object.assign(row.point, clock.style(row, tail));
      return row.point;
    });
    map.draw(points);
    $("#mapped").textContent = number(active.length);
    $("#rate").textContent = number(lastMinute);
    const latest = $("#latest");
    const key = `${storm.id}/${storm.first}/${storm.stop}`;
    if (latest.dataset.key !== key) {
      latest.dataset.key = key;
      latest.innerHTML =
        active
          .slice(-3)
          .reverse()
          .map(
            (r) =>
              `<button data-flash="${r.point.id}"><span>${getClock(r.time, true)}</span><b>${number(r.value)}</b></button>`,
          )
          .join("") || `<small>No flashes in this window</small>`;
    }
    const pct = ((time - storm.start) * 100) / Number(slider.max);
    const past = Math.min(pct, (tail * minute * 100) / Number(slider.max));
    slider.value = time - storm.start;
    slider.setAttribute("aria-valuetext", getClock(time, true) + " UTC");
    slider.style.setProperty("--progress", pct + "%");
    $("#activity").style.setProperty("--progress", pct + "%");
    $("#tail-range").style.cssText = `left:${pct - past}%;width:${past}%`;
    $("#clock").innerHTML =
      `<span>${dateLabel(time, "date")}, ${new Date(time).getUTCFullYear()}</span>${getClock(time)}`;
  }
  function drawTimeline() {
    const bins = minuteCounts(storm);
    const peak = Math.max(...bins);
    $("#high-rate").textContent = `Peak ${peak}/min`;
    $("#activity").innerHTML = bins
      .map((n) => `<span style="height:${(100 * n) / peak}%"></span>`)
      .join("");
    $("#minutes").innerHTML = Array.from(
      { length: 7 },
      (_, i) =>
        `<span style="left:${(i * 100) / 6}%">${dateLabel(storm.start + ((storm.end - storm.start) * i) / 6, "time")}</span>`,
    ).join("");
  }
  function setTail(value) {
    tail = value;
    for (const button of root.querySelectorAll("[data-minutes]")) {
      const chosen = Number(button.dataset.minutes) === tail;
      button.classList.toggle("active", chosen);
      button.setAttribute("aria-pressed", String(chosen));
    }
    $("#oldest").textContent = `${tail}m ago`;
    render();
  }
  function choose(region) {
    storm = {
      ...region,
      start: Date.parse(region.start),
      end: Date.parse(region.end),
      rows: region.rows.map((r, id) => ({
        ...r,
        point: {
          id,
          lat: r.lat,
          lon: r.lon,
          symbol: "flash",
          label: `${getClock(r.time, true)} UTC · ${number(r.value)} fJ`,
        },
      })),
    };
    picker.value = region.id;
    setAnalysisParameter("storm", region.id);
    slider.max = storm.end - storm.start;
    clock.choose(storm, performance.now());
    $("#study-period").textContent =
      `${dateLabel(storm.start, "date")} · ${dateLabel(storm.start, "time")} – ${dateLabel(storm.end, "time")} UTC`;
    $("#location").textContent = "Storm region · " + region.title;
    $("#total").textContent = number(storm.rows.length);
    fit();
    drawTimeline();
    setTail(tail);
  }
  function seek(value) {
    setPlay(false);
    clock.seek(value);
    render();
  }
  function tick(now) {
    if (!clock.playing) return;
    clock.advance(now);
    render();
    animation = requestAnimationFrame(tick);
  }
  function setPlay(value) {
    if (value === clock.playing) return;
    clock.setPlaying(value, performance.now());
    const button = $("#play");
    button.title = (value ? "Pause" : "Play") + " storm replay";
    button.setAttribute("aria-label", button.title);
    button.innerHTML = icon(value ? "pause" : "play", 20);
    if (value) animation = requestAnimationFrame(tick);
    else cancelAnimationFrame(animation);
  }
  $("#speed").value = clock.speed;
  $("#speed").onchange = (e) => {
    clock.setSpeed(Number(e.target.value), performance.now());
    render();
  };
  $("#play").onclick = () => setPlay(!clock.playing);
  $("#restart").onclick = () => {
    seek(storm.start);
    setPlay(true);
  };
  slider.oninput = () => seek(storm.start + Number(slider.value));
  slider.onkeydown = (e) => {
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      e.preventDefault();
      seek(clock.time + (e.key === "ArrowRight" ? 1 : -1) * (e.shiftKey ? minute : 1000));
    }
  };
  $("#latest").onclick = (e) => {
    const b = e.target.closest("[data-flash]");
    if (b) inspect(+b.dataset.flash);
  };
  $("#plus").onclick = () => map.zoomBy(1);
  $("#minus").onclick = () => map.zoomBy(-1);
  $("#reset").onclick = fit;
  function loadSource({ source, choice }) {
    if (sourcePicker) sourcePicker.value = source.key;
    setAnalysisParameter("product", source.key || null);
    const { choices } = source.spec;
    $("label[for=region]").textContent = source.key ? "Flash cluster" : "Storm region";
    $(".storm-controls .note").textContent = source.key
      ? "Clusters group nearby flashes in the window of each region. A cluster may include several storm cells or part of one."
      : "Dots mark optical flash centers. GLM detects both in-cloud and cloud-to-ground lightning.";
    picker.innerHTML = choices.map((c) => `<option value="${esc(c.id)}">${esc(c.title)}</option>`).join("");
    picker.onchange = () => {
      choose(choices.find((c) => c.id === picker.value));
      updateAddress();
    };
    // Different algorithms may reuse the same cluster identifiers.
    delete $("#latest").dataset.key;
    choose(choice);
  }
  function updateAddress() {
    const params = new URLSearchParams(pages ? location.hash.split("?")[1] : location.search);
    params.set("view", observations ? "observations" : "storm");
    if (observations) params.set("tab", "events");
    if (sourcePicker?.value) params.set("product", sourcePicker.value);
    else params.delete("product");
    params.set("storm", picker.value);
    history.replaceState(history.state, "", (pages ? location.hash.split("?")[0] : "") + "?" + params);
  }
  if (sourcePicker)
    sourcePicker.onchange = () => {
      setPlay(false);
      loadSource(stormSelection(sources, sourcePicker.value));
      updateAddress();
    };
  for (const b of root.querySelectorAll("[data-minutes]"))
    b.onclick = () => setTail(Number(b.dataset.minutes));
  loadSource({ source, choice: initial });
  if (query.get("play") === "1") setPlay(true);
  return () => {
    clock.setPlaying(false);
    cancelAnimationFrame(animation);
    if (geography) geography.destroy();
    map.destroy();
  };
}
