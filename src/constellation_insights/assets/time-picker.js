// Calendar math and input fields are UTC, including across local DST changes.
const pollOptions = new Map([[15, "15 seconds"], [30, "30 seconds"], [60, "1 minute"], [300, "5 minutes"], [900, "15 minutes"]]);

function pollSeconds(search) {
  const seconds = Number(new URLSearchParams(search).get("poll"));
  return pollOptions.has(seconds) ? seconds : 60;
}

// The composed host supplies date bounds and presets. The weekly application
// supplies a publication history and, when available, live refresh controls.
function bindTimeControl(host) {
  const settings = JSON.parse(host.dataset.calendar);
  const [start, end] = settings.period.map(Date.parse);
  const model = {period: {start, end}, publication: {end: settings.bounds[1]}};
  timePicker(host, model, settings, (interval, preset) =>
    openTimeRange(settings, preset ? {window: preset} : interval));
  host.querySelector(".range-form strong").textContent = settings.label + " (UTC)";
}

// Load this page for another range, with its other choices and current selections.
function openTimeRange(settings, selected) {
  const query = new URLSearchParams(settings.other);
  for (const [key, value] of Object.entries(selected)) query.set(key, value);
  const target = withShared("?" + query, location.search);
  markCarried(location.pathname, target);
  if (!settings.persist) {
    location.assign(target);
    return;
  }
  // Use the current page after in-place notebook navigation. Only a deliberate
  // Apply can change a preference. Opening a shared link is read-only.
  const form = document.createElement("form");
  form.method = "post";
  form.action = "preferences/window/" + target;
  document.body.append(form);
  form.submit();
}

function timePicker(host, model, {weeks, pinned, bounds, presets, maxDays = bounds ? null : 30}, open) {
  const $ = selector => host.querySelector(selector);
  const day = 86_400_000;
  const windows = Object.keys(weeks || {}).map(key => Date.parse(key));
  const [oldest, newest] = bounds ? bounds.map(Date.parse)
    : [Math.min(...windows) - 7 * day, Math.max(...windows)];
  const stamp = ms => new Date(ms).toISOString().slice(0, 16);
  const cut = Date.parse(model.publication.end);
  const interval = pollSeconds(location.search);
  const choices = Object.entries(presets || {"6h":6, "24h":24, "3d":72, "7d":168, "14d":336, "30d":720});
  const caption = hours => {
    const [n, unit] = hours >= 48 && hours % 24 === 0 ? [hours / 24, "day"]
      : Number.isInteger(hours) ? [hours, "hour"] : [Math.round(hours * 60), "minute"];
    return n + " " + unit + (n === 1 ? "" : "s");
  };
  const arrow = (id, label, side) => typeof btn === "function" ? btn(id, label, "chevron-" + side)
    : `<button type="button" id="${id}" aria-label="${label}">${side === "left" ? "‹" : "›"}</button>`;
  host.innerHTML = `${bounds ? "" : pinned ? "<p>Server pinned to one publication.</p>" : `
    <div class="live-controls"><button id="go-live"><i></i>Live</button>
      <label>Check for updates every <select id="live-poll">${[...pollOptions].map(([s, label]) =>
        `<option value="${s}" ${s === interval ? "selected" : ""}>${label}</option>`).join("")}</select></label>
      </div>`}
    <small>Available ${stamp(oldest).replace("T", " ")} – ${stamp(newest).replace("T", " ")} UTC</small>
    <div class="range-picker">
      <div class="calendar-body">
        <div class="month-nav">${arrow("prev-month", "Previous month", "left")}<b aria-live="polite"></b>${arrow("next-month", "Next month", "right")}</div>
        <div class="month-days"></div>
      </div>
      <form class="range-form">
        <strong>Historic · up to 30 days (UTC)</strong>
        <label>From<input required type="datetime-local" id="range-from"></label>
        <label>To (exclusive)<input required type="datetime-local" id="range-to" max="${stamp(newest)}"></label>
        <div class="range-presets">${choices.map(([,h], i) => `<button type="button" data-index="${i}" data-hours="${h}">Last ${caption(h)}</button>`).join("")}</div>
        <small role="status" id="range-message"></small>
        <button id="apply-range">Apply time range</button>
      </form>
    </div>`;
  if (!bounds && !pinned) $("#go-live").onclick = () => open({});
  const from = $("#range-from"), to = $("#range-to"), message = $("#range-message");
  if (bounds) from.min = to.min = stamp(oldest);
  const grid = $(".month-days");
  let month, firstClick, preset;
  const monthStart = (ms, delta = 0) => {
    const date = new Date(ms);
    return Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + delta, 1);
  };
  const covered = (a, b) => bounds ? a < newest && b > oldest
    : windows.some(t => t > a && t - 7 * day < b);
  function draw() {
    const a = Date.parse(from.value + "Z"), b = Date.parse(to.value + "Z");
    const error = !(a < b) ? "Choose an end after the start."
      : bounds && (a < oldest || b > newest) ? "Choose dates within the available range."
      : maxDays && b - a > maxDays * day ? `Select up to ${maxDays} days.`
      : b > newest ? "End after the latest publication."
      : !covered(a, b) ? "No publications in this range." : "";
    message.textContent = error || (firstClick != null ? "Choose the last day or apply this day."
      : a < oldest ? `Partial coverage from ${stamp(oldest).replace("T", " ")}.`
      : bounds ? "Applies across notebooks." : "Choose up to 30 days.");
    message.classList.toggle("error", !!error);
    $("#apply-range").disabled = !!error;
    for (const button of host.querySelectorAll("[data-hours]")) {
      button.setAttribute("aria-pressed", String(b === newest && b - a === Number(button.dataset.hours) * 3600000));
    }
    const next = monthStart(month, 1);
    $("#prev-month").disabled = month <= monthStart(oldest);
    $("#next-month").disabled = next >= newest;
    $(".month-nav b").textContent = new Date(month).toLocaleDateString("en-US", {timeZone:"UTC", month:"long", year:"numeric"});
    let html = ["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"].map(d => `<span>${d}</span>`).join("");
    html += "<span></span>".repeat(new Date(month).getUTCDay());
    for (let t = month; t < next; t += day) {
      const selected = t < b && t + day > a;
      const edge = selected && (t <= a || t + day >= b);
      const unavailable = covered(t, t + day) ? "" : 'disabled title="No published data on this day"';
      html += `<button data-day="${t}" aria-label="${stamp(t).slice(0,10)}" aria-pressed="${selected}" class="${edge ? "edge" : ""}" ${unavailable}>${new Date(t).getUTCDate()}</button>`;
    }
    grid.innerHTML = html;
  }
  function select(a, b) {
    from.value = stamp(a);
    to.value = stamp(b);
    month = monthStart(b - 1);
    draw();
  }
  for (const field of [from, to]) field.oninput = () => {
    firstClick = preset = null;
    if (field.value) month = monthStart(Date.parse(field.value + "Z"));
    draw();
  };
  $("#prev-month").onclick = () => { month = monthStart(month, -1); draw(); };
  $("#next-month").onclick = () => { month = monthStart(month, 1); draw(); };
  grid.onclick = e => {
    if (!e.target.dataset.day) return;
    preset = null;
    const t = Number(e.target.dataset.day);
    const anchor = firstClick ?? t;
    firstClick = firstClick == null ? t : null;
    select(Math.max(oldest, Math.min(t, anchor)), Math.min(newest, Math.max(t, anchor) + day));
    grid.querySelector(`[data-day="${t}"]`)?.focus();
  };
  $(".range-presets").onclick = e => {
    if (!e.target.dataset.hours) return;
    firstClick = null;
    preset = choices[e.target.dataset.index][0];
    select(newest - Number(e.target.dataset.hours) * 3_600_000, newest);
  };
  $("form").onsubmit = e => {
    e.preventDefault();
    if ($("#apply-range").disabled) return;
    open({from: from.value + "Z", to: to.value + "Z"}, preset);
  };
  select(model.period?.start ?? cut - 7 * day, model.period?.end ?? cut);
}
