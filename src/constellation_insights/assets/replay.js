// One temporal index for both renderers. Inclusively seek the observation
// cursor, then exclude the lower window edge so boundary events count once.
function afterTime(rows, time) {
  let lo = 0,
    hi = rows.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (rows[mid].time <= time) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

function timeSlice(layer, time, hours) {
  const rows = layer.rows;
  const first = afterTime(rows, time - hours * 3600000);
  const stop = afterTime(rows, time);
  if (layer.first === first && layer.stop === stop) return layer.slice;
  layer.first = first;
  layer.stop = stop;
  let active = rows.slice(first, stop);
  if (layer.mode === "stations") {
    // Ascending order ensures later reports supersede earlier ones per station.
    active = [...new Map(active.map((r) => [r.label, r])).values()];
  } else if (layer.mode === "series") active = active.slice(-1);
  layer.slice = active;
  return active;
}

// An outline spans an interval. Keep it through the same trailing window.
function activeOutlines(rows, time, hours) {
  return rows.filter(r => r.time <= time && r.end > time - hours * 3600000);
}

// A period without coverage differs from an observed one without events.
function coverageAt(layer, time, hours) {
  if (layer.available === false) return "unavailable";
  if (!layer.coverage) return "covered";
  const from = time - hours * 3600000;
  return layer.coverage.some(([start, end]) => start <= time && end > from) ? "covered" : "gap";
}

// Add enough vertices for an edge to follow the surface in both projections.
function denseRing(ring) {
  const result = [];
  let [lat, lon] = ring[0];
  for (const [nextLat, value] of [...ring.slice(1), ring[0]]) {
    // Take the short way across the antimeridian without wrapping the result.
    const nextLon = value + 360 * Math.round((lon - value) / 360);
    const n = Math.max(1, Math.ceil(Math.hypot(nextLat - lat, nextLon - lon)));
    for (let i = 0; i < n; i++)
      result.push([lat + (nextLat - lat) * i / n, lon + (nextLon - lon) * i / n]);
    [lat, lon] = [nextLat, nextLon];
  }
  return result;
}

// On the 2D map a ring that goes once around a pole has no area of its own. Close it
// along the Mercator limit on the side of that pole. The globe needs no edge there.
function flatRing(ring) {
  const first = ring[0][1], last = ring.at(-1)[1];
  const around = first + 360 * Math.round((last - first) / 360);
  if (around === first) return ring;
  const pole = ring.reduce((sum, [lat]) => sum + lat, 0) >= 0 ? 85.0511 : -85.0511;
  return [...ring, [ring[0][0], around], [pole, around], [pole, first]];
}

function insideRing(ring, x, y) {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const a = ring[i], b = ring[j];
    if (a.y > y !== b.y > y && x < (b.x - a.x) * (y - a.y) / (b.y - a.y) + a.x) inside = !inside;
  }
  return inside;
}

// `edge` counts the vertices of the outline itself when more close its area, as
// around a pole on the 2D map. Only the outline gets a line.
function drawOutline(ctx, shape, ring, edge = ring.length) {
  const trace = points => points.forEach(({ x, y }, i) => i ? ctx.lineTo(x, y) : ctx.moveTo(x, y));
  ctx.beginPath();
  trace(ring);
  ctx.closePath();
  ctx.globalAlpha = shape.opacity;
  ctx.fillStyle = shape.color + (shape.picked ? "4d" : "26");
  ctx.fill();
  ctx.strokeStyle = shape.color;
  ctx.lineWidth = shape.picked ? 3.2 : 1.8;
  if (edge < ring.length) {
    ctx.beginPath();
    trace(ring.slice(0, edge));
  }
  ctx.stroke();
  ctx.globalAlpha = 1;
}

// Canvas is shared by globe and Mercator projections. Shapes distinguish
// phenomena independently of color. Brightness fades with sample age.
function drawObservation(ctx, point, x, y) {
  const { radius: r, color, symbol, opacity } = point;
  if (point.picked) {
    ctx.beginPath();
    ctx.arc(x, y, r + 6, 0, Math.PI * 2);
    ctx.globalAlpha = 1;
    ctx.lineWidth = 2.4;
    ctx.strokeStyle = "#fff6c9";
    ctx.stroke();
  }
  ctx.globalAlpha = opacity;
  if (symbol === "flash" && point.pulse > 0) {
    ctx.beginPath();
    ctx.arc(x, y, r + 2 + 11 * (1 - point.pulse), 0, Math.PI * 2);
    ctx.fillStyle = ctx.strokeStyle = "#fff6c9";
    ctx.globalAlpha = 0.12 * point.pulse;
    ctx.fill();
    ctx.lineWidth = 1.7;
    ctx.globalAlpha = 0.72 * point.pulse;
    ctx.stroke();
    ctx.globalAlpha = opacity;
  }
  ctx.beginPath();
  switch (symbol) {
    case "diamond":
      ctx.moveTo(x, y - r);
      ctx.lineTo(x + r * 0.85, y);
      ctx.lineTo(x, y + r);
      ctx.lineTo(x - r * 0.85, y);
      ctx.closePath();
      break;
    case "bolt":
      ctx.moveTo(x + 0.34 * r, y - r);
      ctx.lineTo(x - 0.7 * r, y + 0.13 * r);
      ctx.lineTo(x - 0.1 * r, y + 0.13 * r);
      ctx.lineTo(x - 0.35 * r, y + r);
      ctx.lineTo(x + 0.75 * r, y - 0.16 * r);
      ctx.lineTo(x + 0.12 * r, y - 0.16 * r);
      ctx.closePath();
      break;
    default:
      ctx.arc(x, y, r, 0, Math.PI * 2);
  }
  ctx.fillStyle = symbol === "ring" ? "#092222ab" : color;
  ctx.lineWidth = symbol === "ring" ? 1.7 : 1;
  ctx.strokeStyle = symbol === "ring" ? color : "#040b1bca";
  ctx.fill();
  ctx.stroke();
  if (symbol === "ring") {
    ctx.beginPath();
    ctx.arc(x, y, 1.65, 0, Math.PI * 2);
    ctx.fillStyle = color;
    ctx.fill();
  }
  ctx.globalAlpha = 1;
}

// A notebook sends each field as one column, so its names don't repeat per record.
function layerRows(layer) {
  if (!layer.columns) return layer.rows;
  const names = Object.keys(layer.columns);
  return layer.columns.time.map((_, i) => Object.fromEntries(names.map(k => [k, layer.columns[k][i]])));
}

// Keep the original flash palette and 1.2-second outline on the display clock.
// Occurrence color is fixed; only the outline changes as playback advances.
const flashDuration = 1200;
const flashColors = ["#fffef3", "#ffe489", "#f7ab66", "#ed838e", "#ccaff7"];
function flashPulse(displayAge) {
  const t = clamp(displayAge / flashDuration, 0, 1);
  return 1 - t * t * (3 - 2 * t);
}
function flashColor(time, [first, last]) {
  const fraction = (time - first) / (last - first || 1);
  return flashColors[clamp(Math.floor(fraction * flashColors.length), 0, flashColors.length - 1)];
}
function createArrivalPulses(duration) {
  let elapsed = 0;
  const arrivals = new Map();
  return {
    clear: () => arrivals.clear(),
    advance(rows, previous, time, delta, speed) {
      elapsed += delta;
      const stop = afterTime(rows, time);
      for (let i = afterTime(rows, previous); i < stop; i++)
        arrivals.set(rows[i], elapsed - (time - rows[i].time) / speed);
      for (const [row, born] of arrivals) {
        if (elapsed - born < duration) break;
        arrivals.delete(row);
      }
    },
    age(row) {
      const born = arrivals.get(row);
      return born === undefined ? Infinity : elapsed - born;
    },
  };
}

function createReplay(spec) {
  const { start, end } = spec;
  const layers = spec.layers.map((l, i) => {
    const source = layerRows(l);
    let low = Infinity, high = -Infinity;
    for (const { value } of source) {
      low = Math.min(low, value);
      high = Math.max(high, value);
    }
    const range = high - low || 1;
    const rows = source.map((r, j) => ({
      ...r, id: `sample:${i}:${j}`, ...(r.outline && { outline: denseRing(r.outline) }),
    }));
    const { columns, ...rest } = l;
    const timeScale = l.timeScale ?? [rows[0]?.time, rows.at(-1)?.time];
    return { ...rest, rows, low, range, timeScale, index: i };
  });
  const flashRows = layers.filter(l => l.symbol === "flash").flatMap(l => l.rows).sort((a, b) => a.time - b.time);
  const pulses = createArrivalPulses(flashDuration);
  let lastTime, animatedTime;
  // Records that a notebook's selections hold, by layer.
  let hours = spec.hours, picked = null, marked = new Map();
  const isPicked = (l, r) => r.id === picked || !!marked.get(l.key)?.has(r.key);
  function sparkline(layer) {
    const d = layer.rows
      .map((r, i) => {
        const x = (100 * (r.time - start)) / (end - start);
        const y = 27 - 24 * Math.sqrt((r.value - layer.low) / layer.range);
        const gap = i && layer.source?.binHours &&
          r.time - layer.rows[i - 1].time > layer.source.binHours * 3600000;
        return `${i && !gap ? "L" : "M"}${x.toFixed(3)} ${y.toFixed(2)}`;
      })
      .join("");
    return `<div class="spark" ${layer.visible ? "" : "hidden"}>
    <svg viewBox="0 0 100 30" preserveAspectRatio="none" aria-hidden="true">
    <path d="${d}" vector-effect="non-scaling-stroke" fill="none" stroke="currentColor" stroke-width="1.25"/></svg>
    <span></span></div>`;
  }
  function controls() {
    const choices = [1, 3, 6, 12, 24]
      .map(
        (n) =>
          `<option ${hours === n ? "selected" : ""} value="${n}">${n} hour${n === 1 ? "" : "s"}</option>`,
      )
      .join("");
    return `<label class="window">${icon("clock-3", 15)}Trailing window<select id="hours">${choices}</select></label>
      ${layers
        .map(
          (l) => `<div class="phenomenon" style="--tone:${l.color}" data-track="${l.index}">
        <button role="switch" ${l.available === false ? "disabled" : ""} aria-label="${esc(l.title)}" aria-checked="${l.visible && l.available !== false}" data-layer="${l.index}" title="${esc(l.source.description)}">
          <span class="layer-mark">${icon(l.icon, 18)}</span>
          <span class="layer-name">${esc(l.title)}<small data-reading="${l.index}"></small></span><b></b>
        </button>${l.mode === "series" ? sparkline(l) : ""}</div>`,
        )
        .join("")}`;
  }
  function legend() {
    const gradient = flashColors.map((color, i) => `${color} ${i * 20}% ${(i + 1) * 20}%`).join(",");
    return layers.filter(l => l.symbol === "flash" && l.rows.length).map(l => {
      const [first, last] = l.timeScale;
      const minutes = (last - first) / 60000;
      const shown = value => number(Number(value.toFixed(1)));
      return `<div class="flash-legend" aria-label="${esc(l.title)}: minutes since first flash">
        <strong>Minutes since first flash</strong><div class="flash-scale" style="background:linear-gradient(90deg,${gradient})"></div>
        <div class="flash-ticks"><span>0</span><span>${shown(minutes / 2)}</span><span>${shown(minutes)}</span></div>
        <small>First · ${esc(new Date(first).toISOString().replace("T", " ").replace("Z", " UTC"))}</small>
        <small>Outline flashes on arrival · colors stay fixed</small></div>`;
    }).join("");
  }
  function bind(repaint) {
    $("#hours").onchange = (e) => {
      hours = Number(e.target.value);
      repaint();
    };
    for (const b of document.querySelectorAll("[data-layer]")) {
      b.onclick = (e) => {
        e.stopPropagation();
        const l = layers[Number(b.dataset.layer)];
        l.visible = !l.visible;
        b.setAttribute("aria-checked", String(l.visible));
        const graph = b.nextElementSibling;
        if (graph) graph.hidden = !l.visible;
        repaint();
      };
    }
  }
  function append(points, time, shapes) {
    // Scrubbing/restoring a cursor is not an arrival. Repainting the same frame
    // (for example after a pan or pause) must retain its current pulse.
    if (time !== lastTime && time !== animatedTime) pulses.clear();
    lastTime = time;
    for (const l of layers) {
      const outlines = l.geometry === "outlines";
      const active = outlines ? activeOutlines(l.rows, time, hours) : timeSlice(l, time, hours);
      const coverage = coverageAt(l, time, hours);
      const out = $(`[data-reading="${l.index}"]`);
      if (out) {
        let reading;
        if (coverage === "unavailable") reading = "No coverage in this time range";
        else if (!l.visible) reading = "Hidden";
        else if (coverage === "gap") reading = "No coverage at this time";
        else if (outlines) reading = number(active.length) + (active.length === 1 ? " area" : " areas");
        else if (!active.length) reading = l.coverage ? "0 events" : "No samples";
        else if (l.mode === "series") {
          const row = active[0];
          reading = `${number(row.value)} ${l.source.unit} · ${dateLabel(row.time, "time")} UTC`;
        } else reading = number(active.length) + (l.mode === "stations" ? " stations" : " events");
        if (out.textContent !== reading) out.textContent = reading;
        const cursor = out.closest(".phenomenon").querySelector(".spark span");
        if (cursor) cursor.style.left = ((time - start) * 100) / (end - start) + "%";
      }
      if (!l.visible || l.mode === "series") continue;
      if (outlines) {
        for (const r of active) shapes.push({
          id: r.id, ring: r.outline, color: l.color, picked: isPicked(l, r),
          opacity: 1 - 0.52 * clamp((time - r.end) / (hours * 3600000), 0, 1),
          label: l.valued === false
            ? [r.label ?? l.title, `${dateLabel(r.time)} – ${dateLabel(r.end, "time")} UTC`].join(" · ")
            : `${r.label} · ${number(r.value)} ${l.source.unit} · ${dateLabel(r.time)} – ${dateLabel(r.end, "time")} UTC`,
        });
        continue;
      }
      for (const r of active) {
        if (!r.marker) {
          // A notebook layer may have no values. Then every marker has one size.
          const fraction = l.valued === false ? 0.3 : Math.sqrt((r.value - l.low) / l.range);
          const radius = { dot: 2.7, ring: 5, diamond: 3.1, bolt: 4.2, flash: 3.2 }[l.symbol] + fraction * 2.4;
          const reading = l.valued === false ? [] : [`${number(r.value)} ${l.source.unit}`];
          r.marker = {
            id: r.id,
            lat: r.lat,
            lon: r.lon,
            color: l.symbol === "flash" ? flashColor(r.time, l.timeScale) : l.color,
            symbol: l.symbol,
            radius,
            label: [l.title, ...(l.labelled ? [r.label] : []), ...reading, dateLabel(r.time) + " UTC"].join(" · "),
          };
        }
        r.marker.picked = isPicked(l, r);
        r.marker.opacity = 1 - (0.52 * (time - r.time)) / (hours * 3600000);
        if (l.symbol === "flash") r.marker.pulse = flashPulse(pulses.age(r));
        points.push(r.marker);
      }
    }
  }
  function sample(id) {
    const [, i, j] = id.split(":");
    return { layer: layers[i], row: layers[i].rows[j] };
  }
  function pick(id) {
    picked = id;
  }
  // One notebook record by its key, as a selection names it.
  function record(layer, key) {
    return layers.find(l => l.key === layer)?.rows.find(r => r.key === key);
  }
  function setVisible(chosen) {
    for (const l of layers) {
      if (typeof chosen?.[l.key] !== "boolean" || l.available === false) continue;
      l.visible = chosen[l.key];
      const button = $(`[data-layer="${l.index}"]`);
      button?.setAttribute("aria-checked", String(l.visible));
      if (button?.nextElementSibling) button.nextElementSibling.hidden = !l.visible;
    }
    const count = $("#layer-count");
    if (count) count.textContent = layers.filter(l => l.visible && l.available !== false).length;
  }
  return {
    controls, legend, bind, append, sample, pick, record, setVisible, layers,
    advance(from, time, delta, speed) {
      if (time < from || from !== lastTime) {
        pulses.clear();
        if (time < from || from === start) from = -Infinity;
      }
      pulses.advance(flashRows, from, time, delta, speed);
      animatedTime = time;
    },
    get picked() {
      return picked;
    },
    mark(next) {
      marked = next;
    },
    get hours() {
      return hours;
    },
    set hours(value) {
      if (![1, 3, 6, 12, 24].includes(value)) return;
      hours = value;
      if ($("#hours")) $("#hours").value = value;
    },
  };
}

// The data clock controls membership in the tail. The display clock measures
// only time spent playing, so changing speed never stretches a pulse mid-flight.
function createEventClock(speed, pulseDuration) {
  let windowData,
    time,
    last = null;
  const pulses = createArrivalPulses(pulseDuration);
  function seek(value) {
    time = clamp(value, windowData.start, windowData.end);
    pulses.clear();
  }
  function advance(now) {
    if (last === null || now <= last) return;
    const delta = now - last;
    last = now;
    let previous = time;
    time += Math.min(delta, 150) * speed; // Bound data jumps after a stalled frame.
    if (time > windowData.end) {
      seek(windowData.start + ((time - windowData.start) % (windowData.end - windowData.start)));
      previous = -Infinity; // Include arrivals exactly at the loop's start.
    }
    pulses.advance(windowData.rows, previous, time, delta, speed);
  }
  return {
    get time() {
      return time;
    },
    get speed() {
      return speed;
    },
    get playing() {
      return last !== null;
    },
    choose(data, now, initial = data.start) {
      windowData = data;
      seek(time >= windowData.start && time <= windowData.end ? time : initial);
      if (last !== null) last = now;
    },
    setPlaying(on, now) {
      if (on && time >= windowData.end) seek(windowData.start);
      last = on ? now : null;
    },
    setSpeed(value, now) {
      advance(now);
      speed = value;
    },
    seek,
    advance,
    displayAge(row) {
      return pulses.age(row);
    },
  };
}
