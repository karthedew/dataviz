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

// Canvas is shared by globe and Mercator projections. Shapes distinguish
// phenomena independently of color. Brightness fades with sample age.
function drawObservation(ctx, point, x, y) {
  const { radius: r, color, symbol, opacity } = point;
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

function createReplay(spec) {
  const { start, end } = spec;
  const layers = spec.layers.map((l, i) => {
    const values = l.rows.map((r) => r.value);
    const low = Math.min(...values),
      range = Math.max(...values) - low || 1;
    const rows = l.rows.map((r, j) => ({ ...r, id: `sample:${i}:${j}` }));
    return { ...l, rows, low, range, index: i };
  });
  let hours = spec.hours;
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
        <button role="switch" aria-label="${esc(l.title)}" aria-checked="${l.visible}" data-layer="${l.index}" title="${esc(l.source.description)}">
          <span class="layer-mark">${icon(l.icon, 18)}</span>
          <span class="layer-name">${esc(l.title)}<small data-reading="${l.index}"></small></span><b></b>
        </button>${l.mode === "series" ? sparkline(l) : ""}</div>`,
        )
        .join("")}`;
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
  function append(points, time) {
    for (const l of layers) {
      const active = timeSlice(l, time, hours);
      const out = $(`[data-reading="${l.index}"]`);
      if (out) {
        let reading;
        if (!l.visible) reading = "Hidden";
        else if (!active.length) reading = "No samples";
        else if (l.mode === "series") {
          const row = active[0];
          reading = `${number(row.value)} ${l.source.unit} · ${dateLabel(row.time, "time")} UTC`;
        } else reading = number(active.length) + (l.mode === "stations" ? " stations" : " events");
        if (out.textContent !== reading) out.textContent = reading;
        const cursor = out.closest(".phenomenon").querySelector(".spark span");
        if (cursor) cursor.style.left = ((time - start) * 100) / (end - start) + "%";
      }
      if (!l.visible || l.mode === "series") continue;
      for (const r of active) {
        if (!r.marker) {
          const fraction = Math.sqrt((r.value - l.low) / l.range);
          const radius = { dot: 2.7, ring: 5, diamond: 3.1, bolt: 4.2 }[l.symbol] + fraction * 2.4;
          r.marker = {
            id: r.id,
            lat: r.lat,
            lon: r.lon,
            color: l.color,
            symbol: l.symbol,
            radius,
            label: `${l.title} · ${number(r.value)} ${l.source.unit} · ${dateLabel(r.time)} UTC`,
          };
        }
        r.marker.opacity = 1 - (0.52 * (time - r.time)) / (hours * 3600000);
        points.push(r.marker);
      }
    }
    const compact = $("#compact-layers");
    if (compact) {
      const summary = layers
        .filter((l) => l.visible)
        .map((l) => {
          const value =
            l.mode === "series"
              ? l.slice[0]
                ? number(l.slice[0].value) + " " + l.source.unit
                : "—"
              : number(l.slice.length);
          return `<span style="color:${l.color}" title="${esc(l.title)}">${icon(l.icon, 14)} ${esc(value)}</span>`;
        })
        .join("");
      if (compact.dataset.summary !== summary) {
        compact.innerHTML = summary || "No active layers";
        compact.dataset.summary = summary;
      }
    }
  }
  function sample(id) {
    const [, i, j] = id.split(":");
    return { layer: layers[i], row: layers[i].rows[j] };
  }
  return { controls, bind, append, sample, layers };
}

// The data clock controls membership in the tail. The display clock measures
// only time spent playing, so changing speed never stretches a pulse mid-flight.
function createEventClock(speed, pulseDuration) {
  let windowData,
    time,
    last = null,
    elapsed = 0;
  const arrivals = new Map();
  function seek(value) {
    time = clamp(value, windowData.start, windowData.end);
    arrivals.clear();
  }
  function advance(now) {
    if (last === null || now <= last) return;
    const delta = now - last;
    last = now;
    elapsed += delta;
    let previous = time;
    time += Math.min(delta, 150) * speed; // Bound data jumps after a stalled frame.
    if (time > windowData.end) {
      seek(windowData.start + ((time - windowData.start) % (windowData.end - windowData.start)));
      previous = -Infinity; // Include arrivals exactly at the loop's start.
    }
    // Rows are ordered. Interpolate each arrival within the frame, including ties.
    const stop = afterTime(windowData.rows, time);
    for (let i = afterTime(windowData.rows, previous); i < stop; i++) {
      const row = windowData.rows[i];
      arrivals.set(row, elapsed - (time - row.time) / speed);
    }
    for (const [row, born] of arrivals) {
      if (elapsed - born < pulseDuration) break;
      arrivals.delete(row);
    }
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
      const born = arrivals.get(row);
      return born === undefined ? Infinity : elapsed - born;
    },
  };
}
