// Both projections count the entire NOAA catalog by peak time, including
// flares without locations. The GOES flux sample and viewer filters are separate.
function solarFlareCounts({ start, end, events }) {
  const from = Date.parse(start), to = Date.parse(end);
  if (!Number.isFinite(from) || !Number.isFinite(to) || from >= to) return null;
  const day = 86_400_000;
  const first = Math.floor(from / day) * day;
  const empty = () => ({ A: 0, B: 0, C: 0, M: 0, X: 0, Other: 0 });
  const counts = empty();
  const days = [];
  for (let ms = first; ms < to; ms += day) {
    days.push({
      ms, hours: (Math.min(to, ms + day) - Math.max(ms, from)) / 3_600_000,
      counts: empty(), total: 0,
    });
  }
  let total = 0;
  for (const event of events) {
    const peak = Date.parse(event.peak);
    if (!(peak >= from && peak < to)) continue;
    const bin = days[Math.floor((peak - first) / day)];
    const code = String(event.class).trim().toUpperCase();
    const key = /^[ABCMX](?:\d+(?:\.\d+)?)?$/.test(code) ? code[0] : "Other";
    counts[key]++;
    bin.counts[key]++;
    bin.total++;
    total++;
  }
  const classes = Object.keys(counts).filter((k) => k !== "Other" || counts[k]);
  return { from, to, counts, classes, days, total };
}

function solarPlots(data) {
  const summary = data && solarFlareCounts(data);
  if (!summary) return "";
  const { from, to, counts, classes, days, total } = summary;
  const percent = (n) => 100 * n / (total || 1);
  const rows = classes.map((key) => {
    const count = counts[key];
    const share = count ? Number(percent(count).toFixed(1)) : 0;
    return `<li class="sp-${key}">
      <span><i></i>${key}</span>
      <div class="sp-track" aria-hidden="true"><div style="width:${percent(count)}%"></div></div>
      <b>${number(count)}</b><small>${total ? share + "%" : "—"}</small>
    </li>`;
  }).join("");

  const ceiling = 2 * Math.ceil(Math.max(1, ...days.map((d) => d.total)) / 2);
  const columns = days.map((d, i) => {
    const active = classes.filter((key) => d.counts[key]);
    const parts = active.map((key) => `<div class="sp-${key}"
      style="height:${100 * d.counts[key] / d.total}%"></div>`).join("");
    const breakdown = active.map((k) => `${k} ${number(d.counts[k])}`).join(" · ");
    const date = dateLabel(d.ms, "date");
    const coverage = d.hours < 24 ? ` · ${number(d.hours)} h` : "";
    const detail = `${date} UTC${coverage} · ${breakdown || "No reported peaks"}`;
    return `<div class="sp-day${i < days.length / 2 ? "" : " sp-end"}" role="img" tabindex="0"
      aria-label="${detail} · ${number(d.total)} total">
      <div class="sp-stack${coverage ? " sp-partial" : ""}" style="height:${100 * d.total / ceiling}%">
        ${parts}<b>${number(d.total)}</b>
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
      <ul class="sp-counts" aria-label="Flare count and share by X-ray class">${rows}</ul>
      <small>NOAA SWPC · All reported peaks, including unlocated flares</small>
    </figure>
    <figure class="panel">
      <figcaption><h2>Daily flare activity</h2><span>${stamp(from)} – ${stamp(to)} UTC</span></figcaption>
      <div class="sp-days">
        <div class="sp-axis" aria-hidden="true"><span>${ceiling}</span><span>${ceiling / 2}</span><span>0</span></div>
        ${columns}
      </div>
      <small>${partial ? "* Partial UTC day · " : ""}Zero means no reported peaks in the catalog.</small>
    </figure>
  </div>`;
}
