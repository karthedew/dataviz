// Charts accept the same normalized observations as the globe and tile layers.
function chartView(host, rows, type, color, unit, select, scatter = false, period) {
  const histogram = type === "histogram";
  const values = rows.map((r) => r.value);
  const low = Math.min(...values),
    high = Math.max(...values),
    range = high - low || 1;
  const start = period?.start ?? rows[0].time,
    duration = (period?.end ?? rows.at(-1).time) - start || 1;
  const bins = Array.from({ length: 24 }, () => []);
  rows.forEach((r, i) => bins[Math.min(23, Math.floor((24 * (r.value - low)) / range))].push(i));
  const ceiling = histogram ? Math.max(...bins.map((b) => b.length)) : high;
  const base = histogram ? 0 : low;
  const Y = (v) => 93 - ((v - base) / (ceiling - base || 1)) * 86;
  const X = (t) => ((t - start) / duration) * 600;
  const path = rows
    .map((r, i) => `${i ? "L" : "M"}${X(r.time).toFixed(2)} ${Y(r.value).toFixed(2)}`)
    .join("");
  const line = `<defs><linearGradient id="fill" x1="0" y1="0" x2="0" y2="1">
       <stop offset="0%" stop-color="${color}" stop-opacity=".45"/><stop offset="100%" stop-color="${color}" stop-opacity=".02"/>
       </linearGradient></defs>
       <path d="${path} L600 93 H0Z" fill="url(#fill)"/>
       <path d="${path}" fill="none" stroke="${color}" stroke-width="1.7" vector-effect="non-scaling-stroke"/>`;
  const dots =
    histogram || (!scatter && rows.length > 1)
      ? null
      : rows
          .map(
            (r) =>
              `<circle cx="${X(r.time)}" cy="${Y(r.value)}" r="2.2" fill="${color}" opacity=".76"/>`,
          )
          .join("");
  const bars = bins
    .map(
      (b, i) =>
        `<rect x="${25 * i + 2}" y="${Y(b.length)}" width="21" height="${93 - Y(b.length)}" rx="2" fill="${color}"/>`,
    )
    .join("");
  const axes = Array.from({ length: 5 }, (_, i) => {
    const v = histogram
      ? number(low + (i * range) / 4)
      : dateLabel(start + (i * duration) / 4, duration < 86400000 ? "time" : "date");
    return `<span>${v}</span>`;
  }).join("");
  host.innerHTML = `<div class="chart">
        <div class="yticks"><span>${number(ceiling)}</span><span>${number(base)}</span></div>
        <svg preserveAspectRatio="none" viewBox="0 0 600 100">
        <path d="M0 7H600 M0 50H600 M0 93H600" fill="none" stroke="#788db144" stroke-dasharray="4 4"/>
        ${histogram ? bars : (dots ?? line)}
        <g class="pin" visibility="hidden" pointer-events="none" stroke="${color}">
          <path d="M0 0V100" stroke-width="1" vector-effect="non-scaling-stroke"/>
          <circle r="4.5" fill="#101318" stroke-width="2" vector-effect="non-scaling-stroke"/>
        </g></svg><div class="xticks">${axes}</div>
        <div class="cursor" hidden></div><output hidden></output></div>`;
  const target = host.querySelector("svg"),
    cursor = host.querySelector(".cursor"),
    tip = host.querySelector("output");
  function locate(e) {
    const box = target.getBoundingClientRect(),
      fraction = clamp((e.clientX - box.left) / box.width, 0, 0.99999);
    const k = Math.floor(fraction * 24);
    const distance = (r) =>
      Math.hypot(
        (X(r.time) / 600 - fraction) * box.width,
        scatter ? (Y(r.value) / 100) * box.height - e.clientY + box.top : 0,
      );
    const idx = histogram
      ? bins[k][0]
      : rows.reduce((best, r, i) => (distance(r) < distance(rows[best]) ? i : best), 0);
    const r = rows[idx];
    tip.textContent = histogram
      ? `${number(low + (range * k) / 24)} – ${number(low + (range * (k + 1)) / 24)} ${unit} · ${bins[k].length} records`
      : `${dateLabel(r.time)} UTC · ${number(r.value)} ${unit}`;
    cursor.hidden = tip.hidden = false;
    const offset = (histogram ? (k + 0.5) / 24 : X(r.time) / 600) * box.width;
    cursor.style.left = offset + "px";
    tip.style.left = clamp(offset - tip.offsetWidth / 2, 0, box.width - tip.offsetWidth) + "px";
    return idx;
  }
  target.onpointermove = locate;
  target.onpointerleave = () => {
    cursor.hidden = tip.hidden = true;
  };
  if (select)
    target.onclick = (e) => {
      const i = locate(e);
      if (i != null) select(i);
    };
  // The selected timestamp stays marked independently of the hover cursor.
  const pin = target.querySelector(".pin");
  return (row) => {
    pin.setAttribute("visibility", row ? "visible" : "hidden");
    if (row) {
      pin.setAttribute("transform", `translate(${X(row.time)} 0)`);
      pin.querySelector("circle").setAttribute("cy", Y(row.value));
    }
  };
}
