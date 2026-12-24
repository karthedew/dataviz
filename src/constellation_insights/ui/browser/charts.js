// Time-series geometry, UTC axes, marker piles, brushing and linked cursors.
function workspaceCharts({ Component, host, esc, text, onPick, stepThrough, press, brushed }) {
  const short = (v) => text(Number.isInteger(v) ? v : Number(v.toPrecision(6)));
  const months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(" ");
  const second = 1000, minute = 60 * second, hour = 60 * minute, day = 24 * hour;
  const pad = (n) => String(n).padStart(2, "0");
  function dayLabel(t) {
    const d = new Date(t);
    return `${d.getUTCDate()} ${months[d.getUTCMonth()]}`;
  }
  function clock(t, seconds) {
    const d = new Date(t);
    const hm = `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}`;
    return seconds ? `${hm}:${pad(d.getUTCSeconds())}` : hm;
  }
  const stamp = (t) => `${dayLabel(t)} ${clock(t, t % minute !== 0)}`;

  const steps = [1, 2, 5, 10, 15, 30].map((n) => n * second)
    .concat([1, 2, 5, 10, 15, 30].map((n) => n * minute), [1, 2, 3, 6, 12].map((n) => n * hour),
      [1, 2, 5, 10, 30, 90, 365].map((n) => n * day));
  function timeTicks(from, to, count) {
    const step = steps.find((s) => (to - from) / s <= count) ?? steps.at(-1);
    const ticks = [];
    for (let t = Math.ceil(from / step) * step; t <= to; t += step) {
      const before = ticks.at(-1)?.[0];
      const newDay = before === undefined || Math.floor(before / day) !== Math.floor(t / day);
      const time = clock(t, step < minute);
      ticks.push([t, step >= day || (newDay && t % day === 0) ? dayLabel(t) : time]);
    }
    return ticks;
  }
  function valueTicks(low, high, count) {
    const rough = (high - low) / count, power = 10 ** Math.floor(Math.log10(rough));
    const step = power * [1, 2, 5, 10].find((n) => n * power >= rough);
    const ticks = [];
    for (let i = Math.ceil(low / step); i * step <= high; i++) ticks.push(Number((i * step).toPrecision(12)));
    return ticks;
  }

  // Split where a value is missing or neighbors are too far apart to connect.
  function segments(points, tolerance) {
    const runs = [];
    let run = null, before = null;
    for (const p of points) {
      if (p[1] === null) run = null;
      else {
        if (!run || (tolerance && p[0] - before > 2 * tolerance)) runs.push((run = []));
        run.push(p);
      }
      before = p[0];
    }
    return runs;
  }
  // The nearest sample with a value, at most `tolerance` milliseconds away.
  function nearest(points, t, tolerance) {
    let low = 0, high = points.length;
    while (low < high) {
      const mid = (low + high) >> 1;
      if (points[mid][0] < t) low = mid + 1;
      else high = mid;
    }
    let best = null;
    const look = (i, step) => {
      for (; points[i] && Math.abs(points[i][0] - t) <= tolerance; i += step)
        if (points[i][1] !== null) {
          if (!best || Math.abs(points[i][0] - t) < Math.abs(best[0] - t)) best = points[i];
          return;
        }
    };
    look(low - 1, -1);
    look(low, 1);
    return best;
  }
  // Markers closer than `gap` pixels stack, so records at one time stay separate.
  // Without room for another level they share the top one, as a pile.
  function stack(marks, gap, levels) {
    const last = [];
    let pile = -1;
    return marks.map(([id, t, x]) => {
      const covers = (level) => last[level] !== undefined && x - last[level] < gap;
      let level = 0;
      while (level < levels - 1 && covers(level)) level++;
      const top = level === levels - 1;
      if (top && !covers(level)) pile++;
      last[level] = x;
      return [id, t, x, level, top ? pile : -1];
    });
  }
  // One line or several: each has a label, a color and its own points.
  const lines = (view) => view.series ?? [{ label: view.label, color: view.color, points: view.points }];
  const tint = (color) => (color ? ` style="--series-color:${esc(color)}"` : "");
  // What the chart says about the samples nearest to the cursor, one per line.
  function reading(found, unit, tolerance) {
    const known = found.filter(({ sample }) => sample);
    if (!known.length) return `No sample within ${tolerance}`;
    const words = (v) => `${short(v)}${unit ? ` ${unit}` : ""}`;
    const together = known.every(({ sample }) => sample[0] === known[0].sample[0]);
    const each = found.map(({ label, sample }) => `${found.length > 1 ? `${label} ` : ""}${sample ? words(sample[1]) : "—"}${sample && !together ? ` at ${stamp(sample[0])}` : ""}`);
    return each.join(" · ") + (together ? ` at ${stamp(known[0].sample[0])}` : "");
  }

  class Series extends Component {
    connectedCallback() {
      super.connectedCallback();
      if (this.store) this.watch();
    }
    watch() {
      this.sizes ??= new ResizeObserver(() => this.paint());
      this.sizes.disconnect();
      this.sizes.observe(this.$(".plot"));
    }
    disconnectedCallback() {
      this.sizes?.disconnect();
      super.disconnectedCallback();
    }
    draw() {
      const { marks, label, unit, brush } = this.view, series = lines(this.view);
      this.content(`<div class="bar"><b>${esc(label)}${unit ? ` <span class="note">${esc(unit)}</span>` : ""}</b>
          <span class="readout"></span><span class="grow"></span>
          <span class="note message" role="status"></span>
          <button class="filter" hidden>Filter</button><button class="clear" hidden>Clear filter</button>
          <button class="apply" hidden>Use as application time range</button></div>
        ${series.length > 1 ? `<div class="legend">${series.map((s) => `<span${tint(s.color)}><i></i>${esc(s.label)}</span>`).join("")}</div>` : ""}
        <p class="note unavailable" hidden></p>
        <div class="plot" tabindex="-1"><svg role="group" aria-label="${esc(label)} over time"></svg></div>`);
      const times = [...series.flatMap((s) => s.points), ...marks.map(([, t]) => [t])].map(([t]) => t);
      this.from = times.reduce((a, b) => Math.min(a, b), Infinity);
      this.to = times.reduce((a, b) => Math.max(a, b), -Infinity);
      if (this.from === this.to) [this.from, this.to] = [this.from - minute, this.to + minute];
      const values = series.flatMap((s) => s.points.map((p) => p[1])).filter((v) => v !== null);
      let low = values.reduce((a, b) => Math.min(a, b), Infinity), high = values.reduce((a, b) => Math.max(a, b), -Infinity);
      const room = (high - low) * 0.06 || Math.abs(high) * 0.1 || 1;
      [this.low, this.high] = values.length ? [low - room, high + room] : [0, 1];
      this.empty = !times.length ? "No samples" : values.length ? "" : "No samples";
      const chosen = () => this.store.preview ?? (brush && this.store.range(brush.name));
      this.$(".filter").onclick = () => this.store.filter(brush.name, this.store.preview);
      this.$(".clear").onclick = () => this.store.filter(brush.name, null);
      this.$(".apply").onclick = () => {
        const message = this.$(".message");
        message.textContent = "";
        host.useRange(chosen(), (accepted, reason) => {
          message.textContent = accepted ? "" : `Time range not applied: ${reason || "refused"}`;
        });
      };
      const svg = this.$("svg");
      onPick(svg, ".mark", (id) => this.pick(id));
      stepThrough(this, svg);
      svg.onpointerdown = (e) => {
        if (e.button || e.target.closest(".mark") || !times.length) return;
        this.drag = { x: e.clientX, time: this.timeAt(e) };
      };
      svg.onpointermove = (e) => {
        if (!times.length) return;
        if (this.drag && !this.drag.moved && Math.abs(e.clientX - this.drag.x) > 3) {
          this.drag.moved = true;
          this.$(".plot").focus({ preventScroll: true }); // so that Escape arrives here
          svg.setPointerCapture(e.pointerId);
        }
        const t = this.timeAt(e);
        if (this.drag?.moved) this.store.brush(brushed(this.drag.time, t, this.to));
        this.store.hover(t, this);
      };
      svg.onpointerup = (e) => {
        // A click sets the cursor and dismisses a range that nobody applied.
        if (this.drag && !this.drag.moved) {
          this.store.brush(null);
          this.store.move(this.drag.time);
        }
        this.drag = null;
      };
      svg.onpointercancel = () => (this.drag = null);
      svg.onpointerleave = () => this.store.hover(null, this);
      this.onkeydown = (e) => e.key === "Escape" && this.store.brush(null);
      this.size = "";
      this.watch(); // new data brings a new plot element
      this.paint();
    }
    timeAt(e) {
      const box = this.$("svg").getBoundingClientRect();
      const part = (e.clientX - box.left - this.left) / (this.width - this.left - 8);
      return Math.round(this.from + (this.to - this.from) * Math.max(0, Math.min(1, part)));
    }
    x(t) {
      return this.left + ((t - this.from) / (this.to - this.from)) * (this.width - this.left - 8);
    }
    paint() {
      const svg = this.$("svg"), { width, height } = svg.getBoundingClientRect();
      if (!width || !height || this.size === `${width} ${height}`) return;
      this.size = `${width} ${height}`;
      this.classList.toggle("narrow", width < 520);
      svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
      this.width = width;
      if (this.empty && this.from > this.to) {
        svg.innerHTML = `<text x="${width / 2}" y="${height / 2}" text-anchor="middle">${this.empty}</text>`;
        return;
      }
      const { marks, tolerance } = this.view, series = lines(this.view), bottom = height - 18;
      const ticks = this.empty ? [] : valueTicks(this.low, this.high, Math.max(2, Math.floor(bottom / 45)));
      this.left = 12 + 7 * Math.max(3, ...ticks.map((v) => short(v).length));
      const levels = Math.max(1, Math.floor((bottom * 0.4) / 11));
      const placed = stack(marks.map(([id, t]) => [id, t, this.x(t)]).sort((a, b) => a[1] - b[1]), 10, levels);
      this.places = new Map(); // the records of each pile, by its number
      const piles = [];
      for (const m of placed.filter((m) => m[4] >= 0)) {
        const pile = (piles[m[4]] ??= { ids: [] });
        this.places.set(String(m[4]), pile.ids);
        m.push(pile.ids.push(m[0])); // its place in the pile
        [, , pile.at, pile.level] = m;
      }
      // Markers get their own lane, so they never hide a sample.
      const lane = marks.length ? 11 * (1 + Math.max(...placed.map((m) => m[3]))) + 2 : 0;
      const y = (v) => bottom - lane - 4 - ((v - this.low) / (this.high - this.low)) * Math.max(0, bottom - lane - 10);
      this.y = y;
      this.bottom = bottom;
      const line = (points) => segments(points, tolerance?.[0]).map((run) =>
        `M${run.map(([t, v]) => `${this.x(t).toFixed(1)} ${y(v).toFixed(1)}`).join("L")}${run.length === 1 ? "h0" : ""}`).join("");
      const name = this.spec?.name ?? "";
      svg.innerHTML = `${ticks.map((v) => `<path class="grid" d="M${this.left} ${y(v)}H${width - 8}"/><text x="${this.left - 6}" y="${y(v) + 4}" text-anchor="end">${esc(short(v))}</text>`).join("")}
        ${timeTicks(this.from, this.to, Math.max(1, Math.floor((width - this.left) / 80))).map(([t, words]) => {
          // The unit stands in the left corner. A label is about 6 pixels per letter.
          const at = this.x(t), edge = at > width - 30 ? "end" : at - 3 * words.length < 30 ? "start" : "middle";
          return `<path class="grid" d="M${at} ${bottom}v4"/><text x="${edge === "end" ? width - 2 : at}" y="${height - 3}" text-anchor="${edge}">${words}</text>`;
        }).join("")}
        <text x="0" y="${height - 3}">UTC</text><path class="grid" d="M${this.left} ${bottom}H${width - 8}"/>
        <rect class="band applied" y="1" height="${bottom - 2}" visibility="hidden"/><rect class="band preview" y="0" height="${bottom}" visibility="hidden"/>
        ${series.map((s) => `<path class="line"${tint(s.color)} d="${line(s.points)}"/>`).join("")}
        ${this.empty ? `<text x="${width / 2}" y="${height / 3}" text-anchor="middle">${this.empty}</text>` : ""}
        <line class="cursor" y1="0" y2="${bottom}" visibility="hidden"/>${series.map((s) => `<circle class="sample"${tint(s.color)} r="5" visibility="hidden"/>`).join("")}
        <g>${piles.filter(({ ids }) => ids.length > 1).map(({ ids, at, level }) => {
          const right = at > width - 24;
          return `<text class="count" x="${right ? at - 7 : at + 7}" y="${bottom - 3 - level * 11}" text-anchor="${right ? "end" : "start"}">${ids.length}</text>`;
        }).join("")}</g>
        <g>${placed.map(([id, t, at, level, pile, n]) => {
          const top = bottom - 6 - level * 11, total = piles[pile]?.ids.length;
          const among = total > 1 ? `, ${n} of ${total} here` : "";
          return `<g class="mark" role="button" tabindex="0" data-id="${esc(id)}" data-place="${pile}" aria-label="${esc(`${name} ${id}, ${stamp(t)} UTC${among}`)}"><title>${esc(`${id} · ${stamp(t)} UTC${among}`)}</title>
            <line class="stem" x1="${at}" x2="${at}" y1="0" y2="${top}"/><rect class="hit" x="${at - 6}" y="${top - 5.5}" width="12" height="11"/><circle class="dot" cx="${at}" cy="${top}" r="4.5"/></g>`;
        }).join("")}</g>`;
      if (this.store?.views.has(this)) this.store.tell(this);
    }
    show(s) {
      super.show(s);
      const missing = s ? this.missing(s) : "";
      this.$(".unavailable").textContent = missing;
      this.$(".unavailable").hidden = !missing;
      press(this, s);
      const { brush, marks } = this.view, { preview } = this.store;
      const applied = brush ? this.store.range(brush.name) : null;
      this.band(".preview", preview);
      this.band(".applied", applied);
      this.$(".filter").hidden = !(brush && preview);
      this.$(".clear").hidden = !applied;
      this.$(".apply").hidden = !(host.window && (preview ?? applied));
      const mark = s?.status === "selected" && marks.find(([id]) => id === s.id);
      if (mark) this.store.point(s, mark[1]);
    }
    band(selector, range) {
      const rect = this.$(selector);
      if (!rect) return;
      const [a, b] = (range ?? [0, 0]).map((t) => this.x(Math.max(this.from, Math.min(this.to, t))));
      rect.setAttribute("visibility", b > a ? "visible" : "hidden");
      rect.setAttribute("x", a);
      rect.setAttribute("width", Math.max(0, b - a));
    }
    time(t) {
      const cursor = this.$(".cursor"), samples = this.shadowRoot.querySelectorAll(".sample"), readout = this.$(".readout");
      const { tolerance, unit } = this.view;
      const inside = t !== null && t >= this.from && t <= this.to;
      const found = t !== null && tolerance
        ? lines(this.view).map(({ label, points }) => ({ label, sample: nearest(points, t, tolerance[0]) })) : [];
      let words = t === null ? "" : `${stamp(Math.round(t / second) * second)} UTC`;
      if (found.length) words += ` · ${reading(found, unit, tolerance[1])}`;
      readout.textContent = words;
      this.toggleAttribute("data-cursor", t !== null);
      if (t !== null) this.dataset.cursor = t;
      if (!cursor) return;
      cursor.setAttribute("visibility", inside ? "visible" : "hidden");
      if (inside) for (const end of ["x1", "x2"]) cursor.setAttribute(end, this.x(t));
      samples.forEach((circle, i) => {
        const sample = found[i]?.sample;
        circle.setAttribute("visibility", sample ? "visible" : "hidden");
        if (!sample) return;
        circle.setAttribute("cx", this.x(sample[0]));
        circle.setAttribute("cy", this.y(sample[1]));
      });
    }
  }
  return { short, timeTicks, valueTicks, segments, nearest, stack, reading, tags: { series: Series } };
}
