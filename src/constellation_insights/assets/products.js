// Snapshot products are independent of a page's current browser filters.
function productsButton() {
  return `<button id="products" aria-haspopup="dialog" aria-label="Derived products" title="Derived products">
    ${icon("chart-line", 17)}<span>Products</span></button>`;
}

function productTitle(product) {
  return `${product.name} · v${product.version}`;
}

function productAnalysisLink(model, product) {
  if (!model.analysisUrl) return "";
  const params = new URLSearchParams({
    study: "products",
    product: product.key,
    snapshot: model.snapshot,
  });
  if (model.period) {
    params.set("from", new Date(model.period.start).toISOString());
    params.set("to", new Date(model.period.end).toISOString());
  }
  return `<a href="${esc(model.analysisUrl + "?" + params)}" target="_blank" rel="noopener noreferrer">
    Analyze ${icon("arrow-up-right", 14)}</a>`;
}

function productDetails(product, snapshot) {
  const fields = [
    ["Algorithm", product.key],
    ...Object.entries(product.inputs).map(([name, path]) => ["Input · " + name, path]),
    ...Object.entries(product.parameters).map(([name, value]) => [
      name.replaceAll("_", " "),
      typeof value === "object" ? JSON.stringify(value) : value,
    ]),
    ["Icechunk snapshot", snapshot],
  ];
  return `<details class="product-details"><summary>Inputs and parameters</summary>
    <dl>${fields.map(([name, value]) => `<dt>${esc(name)}</dt><dd>${esc(value)}</dd>`).join("")}</dl></details>`;
}

function productStormList(product, link) {
  const choices = product.storms?.choices;
  if (!choices?.length) return "<p>No flash clusters met the criteria in this snapshot.</p>";
  const total = choices.reduce((n, c) => n + c.rows.length, 0);
  const start = Math.min(...choices.map((c) => Date.parse(c.start)));
  const end = Math.max(...choices.map((c) => Date.parse(c.end)));
  return `<section class="product-clusters">
    <h3>${number(choices.length)} clusters · ${number(total)} flashes</h3>
    <p>${dateLabel(start)} – ${dateLabel(end)} UTC · ${esc(product.storms.source.agency)}</p>
    <div class="product-cluster-list">${choices.map((c) => {
      const params = new URLSearchParams({ view: "observations", tab: "events", product: product.key, storm: c.id });
      return link(
        "lightning",
        `<span>${esc(c.title)}<small>${number(c.rows.length)} flashes · ${dateLabel(c.rows[0].time)} UTC</small></span>
          <span>Replay ${icon("arrow-right", 14)}</span>`,
        "product-cluster",
        "?" + esc(params),
      );
    }).join("")}</div></section>`;
}

// Preserve empty time intervals. Never connect readings across a coverage gap.
function productPlot(rows) {
  let low = -1, high = -1, populated = 0;
  rows.forEach((r, i) => {
    if (!Number.isFinite(r.value)) return;
    populated++;
    if (low < 0 || r.value < rows[low].value) low = i;
    if (high < 0 || r.value > rows[high].value) high = i;
  });
  if (!populated) return null;
  const min = rows[low].value, max = rows[high].value;
  const points = rows.map(({ value }, i) => ({
    x: rows.length === 1 ? 50 : (i * 100) / (rows.length - 1),
    y: !Number.isFinite(value) ? null : max === min ? 50 : 94 - ((value - min) * 88) / (max - min),
  }));
  const path = points.map(({ x, y }, i) =>
    y == null ? "" : `${points[i - 1]?.y == null ? "M" : "L"}${x.toFixed(2)} ${y.toFixed(2)}`
  ).join(" ");
  return { low, high, populated, points, path };
}

function productReading(value) {
  return value == null ? "No data" : value && Math.abs(value) < 0.001 ? value.toPrecision(3) : number(value);
}

function showProductSeries(host, model, product) {
  const { rows, variable, unit } = product;
  const plot = productPlot(rows);
  if (!plot) {
    host.innerHTML = "<p>No populated intervals in this snapshot.</p>";
    return;
  }
  const { low, high, points, populated, path } = plot;
  host.innerHTML = `<div class="product-legend">
      <h3>${esc(variable)} · ${esc(unit)}</h3>${productAnalysisLink(model, product)}
    </div>
    <div class="product-graph">
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        <path d="M0 6H100M0 50H100M0 94H100" stroke="#788db144" stroke-dasharray="3 4"></path>
        <path d="${path}" stroke="var(--accent)"></path>
      </svg>
      ${points.map(({x, y}) => y == null ? "" : `<i style="left:${x}%;top:${y}%"></i>`).join("")}
      <div class="product-marker"><i></i></div>
      <input id="product-time" aria-label="Inspect interval" type="range" min="0" max="${rows.length - 1}" step="1">
    </div>
    <div class="product-axis"><span>${dateLabel(rows[0].time)}</span><span>${dateLabel(rows.at(-1).time)} UTC</span></div>
    <div class="product-readout"><output for="product-time"></output>
      <div class="product-extrema">
        <button data-bin="${low}">Lowest <b>${productReading(rows[low].value)}</b></button>
        <button data-bin="${high}">Highest <b>${productReading(rows[high].value)}</b></button>
      </div>
    </div>
    <p class="product-coverage">${esc(product.source)} · ${populated} of ${rows.length} intervals with data</p>
    <p>${model.period ? "Intervals are recomputed from the selected range, including the start and excluding the end." : "Values use the published data before dashboard filters."} Times mark the start of each interval.</p>`;
  const input = host.querySelector("#product-time");
  const marker = host.querySelector(".product-marker");
  const dot = marker.firstElementChild;
  function inspect(index) {
    const { x, y } = points[index];
    const row = rows[index];
    input.value = index;
    marker.style.left = x + "%";
    dot.hidden = y == null;
    dot.style.top = y + "%";
    const label = dateLabel(row.time) + " UTC";
    const reading = productReading(row.value) + (y == null ? "" : " " + unit);
    const count = number(row.count) + (row.count === 1 ? " record" : " records");
    host.querySelector("output").innerHTML = `<b>${esc(reading)}</b><small>${label} · ${count}</small>`;
    input.setAttribute("aria-valuetext", `${label}, ${reading}, ${count}`);
  }
  input.oninput = () => inspect(Number(input.value));
  input.onpointermove = (e) => {
    if (e.pointerType !== "mouse" || e.buttons) return;
    const rect = marker.parentElement.getBoundingClientRect();
    const fraction = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    inspect(Math.round(fraction * (rows.length - 1)));
  };
  for (const button of host.querySelectorAll("[data-bin]"))
    button.onclick = () => inspect(Number(button.dataset.bin));
  inspect(high);
}

function showProducts(model, active, { showDialog, link }) {
  const products = model.products;
  const title = active || products.find((p) => p.kind === "series") || products[0];
  const picker = products.length > 1
    ? `<select id="product-picker" aria-label="Product and version">${products.map((p) =>
        `<option ${p.key === title.key ? "selected" : ""} value="${esc(p.key)}">${esc(productTitle(p))}</option>`
      ).join("")}</select>`
    : `<h3>${esc(productTitle(title))}</h3>`;
  showDialog("Derived products", `<div class="product-panel">${picker}<div id="product-body"></div></div>`);
  function display(product) {
    $("#product-body").innerHTML = `<p>${esc(product.description)}</p>
      <div class="product-preview"></div>${productDetails(product, model.snapshot)}`;
    const preview = $(".product-preview");
    if (product.kind === "storms") preview.innerHTML = productStormList(product, link);
    else showProductSeries(preview, model, product);
  }
  const select = $("#product-picker");
  if (select) select.onchange = () => display(products.find((p) => p.key === select.value));
  display(title);
}
