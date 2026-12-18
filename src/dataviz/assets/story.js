// Each chapter comes from the same notebook rows as the dashboard.
// Its bins carry original row indices, even for station and grid-cell counts.
function storyLayout(model, scene) {
  const { story, source } = model;
  const compact = new Intl.NumberFormat("en-US", {
    notation: "compact",
    maximumSignificantDigits: 3,
  });
  const chapterMarkup = story.chapters
    .map((chapter, i) => {
      const maximum = Math.max(...chapter.bins.map((b) => b.value)) || 1;
      const bars = chapter.bins
        .map((b, j) => {
          const label = number(b.value);
          return `<button data-bin="${j}" aria-pressed="false" ${b.indices.length ? "" : "disabled"}
        aria-label="${esc(b.label)} ${label}" title="${esc(
          b.label,
        )} · ${label}" style="--fraction:${(b.value / maximum) * 100}%">
        <span>${esc(b.label)}</span><i></i><b>${
          i === 0 && label.length > 5 ? compact.format(b.value) : label
        }</b></button>`;
        })
        .join("");
      const next = story.chapters[i + 1];
      return `<section class="chapter" data-chapter="${i}">
      <div class="story-index">0${i + 1} &nbsp; / &nbsp; 0${story.chapters.length} <i></i> ${esc(
        story.title,
      )}</div>
      <h2>${esc(chapter.title)}</h2>
      <p>${esc(chapter.text)}</p>
      <figure><figcaption>${esc(chapter.metric)}</figcaption>
        <div class="story-bars ${i === 0 ? "daily" : ""}">${bars}</div>
      </figure>
      ${
        next
          ? `<button class="story-next" data-jump="${i + 1}">${icon("chevron-down", 16)}${esc(
              next.metric,
            )}</button>`
          : `<button class="story-next" data-jump="0">${icon(
              "chevron-up",
              16,
            )}Back to the start</button>`
      }
    </section>`;
    })
    .join("");
  return `<div class="story-layout">
    <article id="story-scroll" tabindex="0" aria-label="${esc(
      story.title,
    )}">${chapterMarkup}</article>
    <div class="story-stage">
      ${scene}
      <section id="comparison" class="panel">
        <div class="story-status">
          <span id="story-scope" aria-live="polite"></span>
          <button id="story-clear" hidden>Show all</button>
          <button id="story-peak"></button>
        </div>
        <h3 id="plot-title"></h3>
        <div id="story-plot"><canvas tabindex="0" role="slider" aria-label="Explore ${esc(
          source.variable,
        )} readings"
          aria-describedby="plot-title" aria-valuemin="1"></canvas><i class="comparison-pin" hidden></i><output hidden></output></div>
      </section>
    </div>
  </div>`;
}

function storyScope(rows, bin) {
  const group = bin?.indices.length ? new Set(bin.indices) : null;
  const visible = group ? [...group] : rows.map((_, i) => i);
  const peak = visible.reduce((i, j) => (rows[j].value > rows[i].value ? j : i));
  return { group, visible, peak };
}

// The comparison keeps the same axes across chapters. Depth increases downwards.
// A logarithmic axis spreads out the many weak optical, thermal and solar signals.
function storyAxes({ rows, kind, source, period }) {
  const depth = kind === "earthquake" && rows.every((r) => Number.isFinite(r.depth_km));
  const solar = kind === "space_weather";
  const log =
    ["space_weather", "lightning", "fire"].includes(kind) && rows.every((r) => r.value > 0);
  const x = rows.map((r) => (depth ? r.value : solar ? r.time : r.lat));
  const y = rows.map((r) => (depth ? r.depth_km : log ? Math.log10(r.value) : r.value));
  const range = (a) => {
    const low = Math.min(...a),
      high = Math.max(...a);
    return low === high ? [low - 0.5, high + 0.5] : [low, high];
  };
  let [left, right] = depth || solar ? range(x) : [-90, 90];
  if (solar && period) [left, right] = [period.start, period.end];
  if (depth) {
    left = Math.floor(left);
    right = Math.ceil(right);
  }
  let [lo, hi] = range(y);
  if (depth) {
    // Allow negative catalog depths instead of clipping shallow events.
    lo = Math.min(0, Math.floor(lo));
    hi = Math.max(10, Math.ceil(hi / 10) * 10);
  }
  if (log) {
    lo = Math.floor(lo);
    hi = Math.ceil(hi);
  }
  const tx = (t) => left + t * (right - left);
  const ty = (t) => (depth ? lo + t * (hi - lo) : hi - t * (hi - lo));
  return {
    title: depth
      ? "Depth (km) by magnitude"
      : source.variable +
        " (" +
        source.unit +
        ") by " +
        (solar ? "time · UTC" : "latitude") +
        (log ? " · log scale" : ""),
    points: x.map((value, i) => [
      (value - left) / (right - left),
      (y[i] - ty(0)) / (ty(1) - ty(0)),
    ]),
    xTick(t) {
      const v = tx(t);
      if (solar) return dateLabel(v, right - left > 86400000 ? "date" : "time");
      return depth ? "M" + number(v) : v === 0 ? "0°" : Math.abs(v) + "°" + (v < 0 ? "S" : "N");
    },
    yTick(t) {
      const v = ty(t);
      if (log)
        return v < -3 || v >= 4
          ? (10 ** v).toExponential(Number.isInteger(v) ? 0 : 1)
          : number(+(10 ** v).toPrecision(2));
      return number(+v.toFixed(1));
    },
    describe(r) {
      const measure = depth
        ? `M${number(r.value)} · ${number(r.depth_km)} km`
        : `${number(r.value)} ${source.unit}`;
      return `${measure} · ${dateLabel(r.time)} UTC · ${r.label}`;
    },
  };
}

function comparisonPlot(model, select) {
  const { rows, color } = model;
  const axes = storyAxes(model);
  $("#plot-title").textContent = axes.title;
  const canvas = $("#story-plot canvas"),
    tip = $("#story-plot output"),
    pin = $("#story-plot .comparison-pin");
  const ctx = canvas.getContext("2d");
  let points = [],
    active = [],
    current,
    hover,
    group;
  function draw() {
    const w = canvas.clientWidth,
      h = canvas.clientHeight;
    if (!w || !h || !active.length) return;
    const dpr = window.devicePixelRatio || 1;
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    const x = (p) => 49 + (w - 72) * p,
      y = (p) => 10 + (h - 36) * p;
    ctx.font = "11px Inter, system-ui";
    ctx.fillStyle = "#b3b3bc";
    ctx.strokeStyle = "#ffffff20";
    ctx.textAlign = "right";
    for (const t of [0, 0.5, 1]) {
      ctx.fillText(axes.yTick(t), x(0) - 9, y(t) + 4);
      ctx.beginPath();
      ctx.moveTo(x(0), y(t));
      ctx.lineTo(x(1), y(t));
      ctx.stroke();
    }
    ctx.textAlign = "center";
    for (const t of w < 310 ? [0, 0.5, 1] : [0, 0.25, 0.5, 0.75, 1])
      ctx.fillText(axes.xTick(t), x(t), h - 5);
    points = axes.points.map(([u, v]) => [x(u), y(v)]);
    const dot = (i, radius) => {
      ctx.beginPath();
      ctx.arc(...points[i], radius, 0, Math.PI * 2);
      ctx.fill();
    };
    if (group) {
      ctx.fillStyle = "#8791a02b";
      rows.forEach((_, i) => {
        if (!group.has(i)) dot(i, 1.5);
      });
    }
    ctx.fillStyle = color;
    ctx.globalAlpha = active.length > 1500 ? 0.47 : 0.83;
    for (const i of active) dot(i, active.length > 1000 ? 1.7 : 2.5);
    ctx.globalAlpha = 1;
    inspect(hover);
  }
  // Hover moves only the marker. The underlying sample can contain thousands of points.
  function inspect(id) {
    hover = id;
    const target = id ?? current;
    pin.hidden = !points[target];
    tip.hidden = id == null || pin.hidden;
    if (pin.hidden) return;
    pin.style.left = points[target][0] + "px";
    pin.style.top = points[target][1] + "px";
    canvas.setAttribute("aria-valuenow", active.indexOf(target) + 1);
    canvas.setAttribute("aria-valuetext", axes.describe(rows[target]));
    if (tip.hidden) return;
    tip.textContent = axes.describe(rows[id]);
    tip.style.left =
      clamp(points[id][0] - tip.offsetWidth / 2, 0, canvas.clientWidth - tip.offsetWidth) + "px";
    tip.style.top =
      (points[id][1] < canvas.clientHeight / 2
        ? points[id][1] + 9
        : points[id][1] - tip.offsetHeight - 9) + "px";
  }
  function nearest(e) {
    let best = Infinity,
      match;
    for (const i of active) {
      const [x, y] = points[i],
        d = (x - e.offsetX) ** 2 + (y - e.offsetY) ** 2;
      if (d < best) {
        best = d;
        match = i;
      }
    }
    return match;
  }
  canvas.onpointermove = (e) => inspect(nearest(e));
  canvas.onpointerleave = canvas.onblur = () => inspect(null);
  canvas.onclick = (e) => select(nearest(e));
  canvas.onfocus = () => inspect(current ?? active[0]);
  canvas.onkeydown = (e) => {
    const k = e.key;
    const pos = active.indexOf(hover ?? current);
    if (k === "Enter" || k === " ") select(active[Math.max(pos, 0)]);
    else if (k === "Home" || k === "End") inspect(active.at(k === "Home" ? 0 : -1));
    else if (k.startsWith("Arrow"))
      inspect(
        active[
          clamp(pos + (["ArrowLeft", "ArrowDown"].includes(k) ? -1 : 1), 0, active.length - 1)
        ],
      );
    else return;
    e.preventDefault();
  };
  const observer = new ResizeObserver(draw);
  observer.observe(canvas);
  return {
    update(scope) {
      group = scope.group;
      active = scope.visible.slice().sort((a, b) => axes.points[a][0] - axes.points[b][0]);
      current = scope.peak;
      canvas.setAttribute("aria-valuemax", active.length);
      hover = null;
      draw();
    },
    highlight(row) {
      current = row ? rows.indexOf(row) : null;
      inspect(null);
    },
    destroy: () => observer.disconnect(),
  };
}

function mountStory(model, { chapter, select, show }) {
  const { rows, story, source } = model;
  const plot = comparisonPlot(model, select);
  const scroller = $("#story-scroll");
  const sections = [...scroller.querySelectorAll(".chapter")];
  const clear = $("#story-clear"),
    peak = $("#story-peak");
  let current, choice;
  function display(i, binId = null) {
    current = i;
    choice = binId;
    const bin = story.chapters[i].bins[binId];
    const scope = storyScope(rows, bin);
    setAnalysisParameter("story", bin ? `${i + 1}.${binId + 1}` : null);
    sections.forEach((section, j) => {
      section.classList.toggle("active", i === j);
      for (const b of section.querySelectorAll("[data-bin]"))
        b.setAttribute("aria-pressed", String(j === i && +b.dataset.bin === binId));
    });
    const count = scope.visible.length;
    const unit =
      i === 1 && model.kind !== "weather"
        ? " " + source.unit
        : i === 2 && model.kind === "earthquake" && Number.isFinite(rows[0].depth_km)
        ? " km"
        : "";
    $("#story-scope").textContent = bin
      ? bin.label + unit + " · " + number(count) + " of " + number(rows.length)
      : number(count) + (count === 1 ? " observation" : " observations");
    clear.hidden = !scope.group;
    const highest = rows[scope.peak];
    peak.innerHTML = `Peak ${number(highest.value)} ${esc(source.unit)} ${icon(
      "arrow-up-right",
      14,
    )}`;
    peak.title = "Inspect peak · " + dateLabel(highest.time) + " UTC";
    peak.onclick = () => select(scope.peak);
    plot.update(scope);
    show(scope.group, scope.peak);
  }
  function focusChapter(i) {
    display(i, story.chapters[i].focus);
  }
  // Scroll only the article. The map retains its projection and its own zoom.
  scroller.onscroll = () => {
    const line = scroller.scrollTop + scroller.clientHeight * 0.45;
    const index = Math.max(
      0,
      sections.findLastIndex((el) => el.offsetTop <= line),
    );
    if (index !== current) focusChapter(index);
  };
  function jump(i) {
    scroller.scrollTop = sections[i].offsetTop;
    focusChapter(i);
  }
  scroller.onclick = (e) => {
    const jumpButton = e.target.closest("[data-jump]");
    if (jumpButton) {
      const index = +jumpButton.dataset.jump;
      jump(index);
      sections[index].querySelector("button:enabled").focus({ preventScroll: true });
      return;
    }
    const button = e.target.closest("[data-bin]");
    if (!button) return;
    const index = +button.closest(".chapter").dataset.chapter;
    const id = +button.dataset.bin;
    if (index !== current) scroller.scrollTop = sections[index].offsetTop;
    display(index, index === current && choice === id ? null : id);
  };
  clear.onclick = () => display(current);
  jump(Number.isInteger(chapter) ? clamp(chapter - 1, 0, sections.length - 1) : 0);
  return plot;
}
