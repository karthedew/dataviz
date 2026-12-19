// Calendar math and input fields are UTC, including across local DST changes.
const pollOptions = new Map([[15, "15 seconds"], [30, "30 seconds"], [60, "1 minute"], [300, "5 minutes"], [900, "15 minutes"]]);

function pollSeconds(search) {
  const seconds = Number(new URLSearchParams(search).get("poll"));
  return pollOptions.has(seconds) ? seconds : 60;
}

function timePicker(host, model, {weeks, latest, pinned}, open) {
  const day = 86_400_000;
  const windows = Object.keys(weeks).map(key => Date.parse(key));
  const newest = Math.max(...windows), oldest = Math.min(...windows) - 7 * day;
  const stamp = ms => new Date(ms).toISOString().slice(0, 16);
  const cut = Date.parse(model.publication.end);
  const interval = pollSeconds(location.search);
  const presets = [[6, "6 hours"], [24, "24 hours"], [72, "3 days"], [168, "7 days"], [336, "14 days"], [720, "30 days"]];
  host.innerHTML = `${pinned ? "<p>Server pinned to one publication.</p>" : `
    <div class="live-controls"><button id="go-live"><i></i>Live</button>
      <label>Check for updates every <select id="live-poll">${[...pollOptions].map(([s, label]) =>
        `<option value="${s}" ${s === interval ? "selected" : ""}>${label}</option>`).join("")}</select></label>
      </div>`}
    <small>Replay archive: ${stamp(oldest).replace("T", " ")} – ${stamp(newest).replace("T", " ")} UTC</small>
    <div class="range-picker">
      <div class="calendar-body">
        <div class="month-nav">${btn("prev-month", "Previous month", "chevron-left")}<b aria-live="polite"></b>${btn("next-month", "Next month", "chevron-right")}</div>
        <div class="month-days"></div>
      </div>
      <form class="range-form">
         <strong>Historic · up to 30 days (UTC)</strong>
        <label>From<input required type="datetime-local" id="range-from"></label>
        <label>To (exclusive)<input required type="datetime-local" id="range-to" max="${stamp(newest)}"></label>
        <div class="range-presets">${presets.map(([h, label]) => `<button type="button" data-hours="${h}">Last ${label}</button>`).join("")}</div>
        <small role="status" id="range-message"></small>
        <button id="apply-range">Apply time range</button>
      </form>
    </div>`;
  if (!pinned) $("#go-live").onclick = () => open({});
  const from = $("#range-from"), to = $("#range-to"), message = $("#range-message");
  const grid = host.querySelector(".month-days");
  let month, firstClick;
  const monthStart = (ms, delta = 0) => {
    const date = new Date(ms);
    return Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + delta, 1);
  };
  const covered = (a, b) => windows.some(t => t > a && t - 7 * day < b);
  function draw() {
    const a = Date.parse(from.value + "Z"), b = Date.parse(to.value + "Z");
    const error = !(a < b) ? "Choose an end after the start." : b - a > 30 * day
      ? "Select up to 30 days." : b > newest ? "End after the latest publication."
      : !covered(a, b) ? "No publications in this range." : "";
    message.textContent = error || (firstClick != null ? "Choose the last day or apply this day."
      : a < oldest ? `Partial coverage from ${stamp(oldest).replace("T", " ")}.` : "Choose up to 30 days.");
    $("#apply-range").disabled = !!error;
    const next = monthStart(month, 1);
    $("#prev-month").disabled = month <= monthStart(oldest);
    $("#next-month").disabled = next >= newest;
    host.querySelector(".month-nav b").textContent = new Date(month).toLocaleDateString("en-US", {timeZone:"UTC", month:"long", year:"numeric"});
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
    firstClick = null;
    if (field.value) month = monthStart(Date.parse(field.value + "Z"));
    draw();
  };
  $("#prev-month").onclick = () => { month = monthStart(month, -1); draw(); };
  $("#next-month").onclick = () => { month = monthStart(month, 1); draw(); };
  grid.onclick = e => {
    if (!e.target.dataset.day) return;
    const t = Number(e.target.dataset.day);
    const anchor = firstClick ?? t;
    firstClick = firstClick == null ? t : null;
    select(Math.max(oldest, Math.min(t, anchor)), Math.min(newest, Math.max(t, anchor) + day));
    grid.querySelector(`[data-day="${t}"]`)?.focus();
  };
  host.querySelector(".range-presets").onclick = e => {
    if (!e.target.dataset.hours) return;
    firstClick = null;
    select(newest - Number(e.target.dataset.hours) * 3_600_000, newest);
  };
  host.querySelector("form").onsubmit = e => {
    e.preventDefault();
    if ($("#apply-range").disabled) return;
    open({from: from.value + "Z", to: to.value + "Z"});
  };
  select(model.period?.start ?? cut - 7 * day, model.period?.end ?? cut);
}
