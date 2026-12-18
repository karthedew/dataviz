// Use the same event clock as GLM. Rows are indexed by X-ray peak (UTC).
const solarHourMs = 3_600_000;
const solarPulseMs = 1750;

function solarReplayLayout() {
  const button = (id, name, glyph) =>
    `<button class="icon" id="${id}" title="${name}" aria-label="${name}">${icon(glyph, 17)}</button>`;
  return `<div class="sd-player">
    <div class="sd-transport">
      ${button("restart", "Restart solar replay", "rotate-ccw")}
      ${button("play", "Play solar replay", "play")}
      <output id="sd-clock" aria-live="off">Solar replay</output>
      <label>Speed<select id="sd-rate" aria-label="Solar replay speed">
        <option value="0.5">30m/s</option><option value="1">1h/s</option>
        <option value="2" selected>2h/s</option><option value="4">4h/s</option>
        <option value="8">8h/s</option>
      </select></label>
      <label>Flare tail<select id="sd-tail" aria-label="Flare tail">
        <option value="1">1h</option><option value="3">3h</option><option value="6" selected>6h</option>
        <option value="12">12h</option><option value="24">24h</option>
      </select></label>
    </div>
    <div class="sd-seek">
      <div id="sd-spikes" aria-hidden="true"></div><div id="sd-window"></div>
      <input id="sd-time" type="range" aria-label="Solar replay time in UTC" min="0" step="1">
    </div>
    <div class="sd-dates"></div>
  </div>`;
}

function solarReplayWindow(data, events, day) {
  const midnight = Date.parse(day + "T00:00:00Z");
  const start = Math.max(Date.parse(data.start), day ? midnight : -Infinity);
  const end = Math.min(Date.parse(data.end), day ? midnight + solarDayMs : Infinity);
  const rows = events.map((event) => ({ event, time: Date.parse(event.peak) }))
    .filter((r) => r.time >= start && r.time < end).sort((a, b) => a.time - b.time);
  return { start, end, rows };
}

function solarReplayFrame(period, tracks, clock, hours) {
  const time = clock.time;
  const regions = tracks.map((track) => solarRegionAt(track, time)).filter(Boolean);
  const recent = timeSlice(period, time, hours);
  const latest = period.rows[period.stop - 1]?.event;
  const pins = [];
  for (const row of recent) {
    const { event } = row;
    const pulse = Math.max(0, 1 - clock.displayAge(row) / solarPulseMs);
    // W90 flares rotate out of sight immediately after their timestamps.
    // Finish the transient at the limb, without extending the visible track.
    const location = solarFlareAt(event, time, tracks)
      || (pulse > 0 && solarFlareAt(event, row.time, tracks));
    if (!location) continue;
    const fade = (time - row.time) / (hours * solarHourMs);
    pins.push({ event, location, pulse, fade });
  }
  return { regions, pins, latest, recent };
}

function solarRegionDetails(region) {
  const r = region.report;
  return `<div class="sd-top"><h2>NOAA region ${esc(region.id)}</h2></div>
    <p>${region.estimated ? "Estimated" : "Reported"} center · ${Math.abs(region.lat).toFixed(1)}°${region.lat < 0 ? "S" : "N"}
    ${Math.abs(region.lon).toFixed(1)}°${region.lon < 0 ? "E" : "W"}</p>
    <div class="sd-region">
      <h3>Sunspot report</h3><small>${solarDate(r.time)} UTC · ${esc(r.location)}</small>
      ${solarSpotFields(r)}
    </div>`;
}

function mountSolarReplay(data, { select, rememberSelection, showCatalog, playback }) {
  const tracks = solarRegionTracks(data.regions);
  const surface = createSolarSurface($("#sd-surface"));
  const motion = $("#sd-motion");
  const pins = $("#sd-pins");
  const player = $("#play");
  const slider = $("#sd-time");
  const rate = $("#sd-rate");
  const tail = $("#sd-tail");
  const stamp = $("#sd-clock");
  const coverage = $("#sd-coverage");
  const title = $("#sd-title");
  const catalog = $("#sd-catalog");
  if (playback) {
    rate.value = playback.hoursPerSecond;
    tail.value = playback.tailHours;
  }
  const clock = createEventClock(Number(rate.value) * 3600, solarPulseMs);
  let period, active = false, animation, selected, latest, focusedRegion;
  const nodes = new Map();

  function place(key, position, label, className) {
    let button = nodes.get(key);
    if (!button) {
      button = document.createElement("button");
      button.innerHTML = "<i></i>";
      button.className = className;
      button.title = label;
      button.setAttribute("aria-label", label);
      motion.append(button);
      nodes.set(key, button);
    }
    const point = solarDiskPoint(position);
    button.style.left = point.x + "%";
    button.style.top = point.y + "%";
    button.hidden = false;
    return button;
  }

  function render(preferred) {
    const time = clock.time;
    const state = solarReplayFrame(period, tracks, clock, Number(tail.value));
    const regions = state.regions;
    surface.draw((time - Date.parse(data.start)) / solarDayMs);
    const focus = regions.find((r) => r.id === focusedRegion);
    if (preferred || state.latest !== latest || (selected === null && !focus)) {
      selected = preferred || state.latest;
      latest = state.latest;
      if (selected) select(selected);
      else if (latest === undefined) {
        select(null);
        $(".sd-detail").innerHTML = `<h2>Solar replay</h2><p>${period.rows.length
          ? "Waiting for the first flare peak. Select a region to inspect its sunspot report."
          : "No matching flare peaks in this interval."}</p>`;
      }
    }
    if (focus) $(".sd-detail").innerHTML = solarRegionDetails(focus);
    const visible = new Set();
    for (const region of regions) {
      const key = "region-" + region.id;
      visible.add(key);
      const button = place(key, region, "NOAA region " + region.id, "sd-spot");
      button.dataset.region = region.id;
      button.classList.toggle("sd-quiet", !(region.report.spots > 0));
      button.setAttribute("aria-pressed", focus === region);
      button.style.setProperty("--diameter", (9 + Math.sqrt(region.report.area || 0) * .55) + "px");
      button.style.setProperty("--aspect", Math.max(.42, Math.cos(region.lon * RAD)));
    }
    for (const { event, location, pulse, fade } of state.pins) {
      const key = "flare-" + event.id;
      visible.add(key);
      const button = place(key, location, event.class + " flare · " + solarDate(event.peak) + " UTC",
        "sd-pin sd-flash" + (event.position_source === "region" ? " sd-proxy" : ""));
      button.dataset.flare = event.id;
      button.setAttribute("aria-pressed", selected === event);
      button.style.setProperty("--pulse", pulse);
      button.style.setProperty("--flash-size", (24 + (1 - pulse) * 38) + "px");
      button.style.opacity = Math.max(pulse, 1 - .65 * fade);
      button.style.zIndex = selected === event ? 3 : 2;
    }
    for (const [key, node] of nodes) if (!visible.has(key)) node.hidden = true;
    const pct = 100 * (time - period.start) / (period.end - period.start);
    const width = Math.min(pct, 100 * Number(tail.value) * solarHourMs / (period.end - period.start));
    slider.value = time - period.start;
    slider.parentElement.style.setProperty("--progress", pct + "%");
    $("#sd-window").style.cssText = `left:${pct - width}%;width:${width}%`;
    const when = dateLabel(time) + " UTC";
    if (stamp.textContent !== when) {
      stamp.textContent = when;
      slider.setAttribute("aria-valuetext", when);
    }
    const summary = `${regions.length} active region${regions.length === 1 ? "" : "s"} · ${state.recent.length} peak${state.recent.length === 1 ? "" : "s"} in tail · Estimated motion`;
    if (coverage.textContent !== summary) coverage.textContent = summary;
  }

  function tick(now) {
    if (!clock.playing) return;
    clock.advance(now);
    render();
    animation = requestAnimationFrame(tick);
  }
  function play(value) {
    if (clock.playing === value) return;
    if (value && !active) seek(period.start);
    focusedRegion = null;
    clock.setPlaying(value, performance.now());
    player.title = (value ? "Pause" : "Play") + " solar replay";
    player.setAttribute("aria-label", player.title);
    player.innerHTML = icon(value ? "pause" : "play", 18);
    if (value) animation = requestAnimationFrame(tick);
    else cancelAnimationFrame(animation);
  }
  function toggleReplay(on) {
    active = on;
    motion.hidden = catalog.hidden = $("#sd-region-key").hidden = !on;
    pins.hidden = title.hidden = on;
    $("#sd-pin-label").hidden = true;
    slider.parentElement.classList.toggle("sd-scrubbing", on);
  }
  function seek(value, event) {
    play(false);
    if (!active) toggleReplay(true);
    focusedRegion = null;
    selected = latest = null;
    clock.seek(value);
    render(event);
  }
  function jump(event) {
    seek(Date.parse(event.peak), event);
  }
  function load(events, day) {
    play(false);
    const changedDay = period && period.day !== day;
    period = solarReplayWindow(data, events, day);
    period.day = day;
    clock.choose(period, performance.now());
    if (changedDay && day) clock.seek(period.start);
    const span = period.end - period.start;
    slider.max = span;
    slider.value = 0;
    const peak = Math.max(1, ...period.rows.map((r) => solarFlareStrength(r.event)));
    $("#sd-spikes").innerHTML = period.rows.map((r) => {
      const pct = 100 * (r.time - period.start) / span;
      const height = 18 + 82 * Math.sqrt(solarFlareStrength(r.event) / peak);
      return `<i style="left:${pct}%;height:${height}%"></i>`;
    }).join("");
    const short = span < 2 * solarDayMs;
    const n = short ? 4 : Math.min(7, Math.ceil(span / solarDayMs));
    $(".sd-dates").innerHTML = Array.from({length: n + 1}, (_, i) =>
      `<span style="left:${100*i/n}%">${dateLabel(period.start + span * i / n, short ? "time" : "date")}</span>`).join("");
    if (active) seek(clock.time);
    else {
      slider.setAttribute("aria-valuetext", dateLabel(period.start) + " UTC");
      stamp.textContent = "Solar replay";
      surface.draw(0);
    }
  }
  function writeParams(params) {
    params.delete("play");
    if (active) params.set("t", Math.round(clock.time));
    else params.delete("t");
  }
  function open(query) {
    const from = query.has("t") ? Number(query.get("t")) : NaN;
    if (from >= period.start && from <= period.end) {
      const match = period.rows.find((r) => r.event.id === query.get("flare") && r.time === from);
      seek(from, match?.event);
    }
    if (query.get("play") === "1" || (playback?.autoplay && !active)) play(true);
  }
  player.onclick = () => {
    play(!clock.playing);
    if (!clock.playing) rememberSelection();
  };
  $("#restart").onclick = () => { seek(period.start); play(true); };
  catalog.onclick = () => {
    play(false);
    toggleReplay(false);
    showCatalog();
    rememberSelection();
  };
  rate.onchange = () => clock.setSpeed(Number(rate.value) * 3600, performance.now());
  tail.onchange = () => { if (active) render(); };
  slider.oninput = () => seek(period.start + Number(slider.value));
  slider.onchange = rememberSelection;
  slider.onkeydown = (e) => {
    if (!["ArrowLeft", "ArrowRight"].includes(e.key)) return;
    e.preventDefault();
    seek(clock.time + (e.key === "ArrowRight" ? 1 : -1) * solarHourMs * (e.shiftKey ? 24 : 1));
    rememberSelection();
  };
  motion.onclick = (e) => {
    const target = e.target.closest("button");
    if (!target) return;
    if (target.dataset.region) {
      play(false);
      selected = null;
      focusedRegion = target.dataset.region;
      select(null);
      render();
    } else {
      const row = period.rows.find((r) => r.event.id === target.dataset.flare);
      if (row) jump(row.event);
    }
    rememberSelection();
  };
  return {
    load, jump, open, writeParams,
    get active() { return active; },
    destroy() { play(false); surface.destroy(); },
  };
}
