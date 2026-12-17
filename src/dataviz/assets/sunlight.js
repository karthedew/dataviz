// A location is only needed for local elevation. No coordinates are sent to
// the atlas server, saved to browser storage, or inferred from the time zone.
function createDaylight({ timed, change, useClock, focus }) {
  const host = $("#scene");
  const button = $("#sunlight");
  const dialog = document.createElement("section");
  dialog.id = "solar-location";
  dialog.className = "panel";
  dialog.setAttribute("aria-label", "Sunlight and location");
  dialog.setAttribute("popover", "auto");
  dialog.innerHTML = `<div class="panel-heading"><h2>${icon("sun")}Sunlight</h2>${btn("close-light", "Close sunlight", "x")}</div>
  <div class="sun-body">
    <div class="sun-state"><strong id="sun-utc"></strong><small id="sun-local"></small></div>
    <div id="time-source" class="tabs">
      <button data-clock="now">Now</button>
      <button data-clock="archive">${timed ? "Replay" : "Reading"}</button>
    </div>
    <div class="sun-state">Sun overhead at <strong id="subsolar"></strong></div>
    <button class="center-sun">${icon("sun", 16)}Center daylight</button>
    <form id="find-location">
      <div class="place-row"><strong>Local sunlight</strong><button type="button" id="locate">${icon("crosshair", 15)}Use my location</button></div>
      <div class="place-row">
       <label>Latitude<input name="lat" aria-label="Latitude" type="number" step="any" required min="-90" max="90" placeholder="±90°"></label>
       <label>Longitude<input name="lon" aria-label="Longitude" type="number" step="any" required min="-180" max="180" placeholder="±180°"></label>
       <button type="submit">Center</button>
      </div>
      <output id="sun-height"></output>
    </form>
  </div>`;
  host.append(dialog);
  button.setAttribute("popovertarget", dialog.id);
  const form = $("#find-location");
  let current,
    site,
    disposed = false;
  const local = new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZoneName: "short",
  });
  function computeAltitude() {
    if (!site) return;
    const elev = solarElevation(current, ...site);
    $("#sun-height").textContent =
      `Sun ${Math.abs(elev).toFixed(1)}° ${elev < 0 ? "below" : "above"} the horizon`;
  }
  function choose(lat, lon) {
    site = [lat, lon];
    computeAltitude();
    focus(lat, lon);
  }
  $("#close-light").onclick = () => dialog.hidePopover();
  $(".center-sun").onclick = () => {
    const sun = sunAt(current);
    focus(sun.lat, sun.lon);
    dialog.hidePopover();
  };
  form.onsubmit = (event) => {
    event.preventDefault();
    choose(form.elements.lat.valueAsNumber, form.elements.lon.valueAsNumber);
  };
  form.oninput = () => {
    site = null;
    $("#sun-height").textContent = "";
  };
  $("#locate").onclick = () => {
    const error = () => {
      if (!disposed) $("#sun-height").textContent = "Location unavailable. Enter coordinates above.";
    };
    if (!navigator.geolocation) return error();
    site = null;
    $("#sun-height").textContent = "Waiting for location…";
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => {
        if (disposed) return;
        form.elements.lat.value = coords.latitude.toFixed(4);
        form.elements.lon.value = coords.longitude.toFixed(4);
        choose(coords.latitude, coords.longitude);
      },
      error,
      { timeout: 10000, maximumAge: 60000 },
    );
  };
  dialog.ontoggle = () => {
    if (!dialog.matches(":popover-open")) return;
    const box = button.getBoundingClientRect();
    dialog.style.right = `${Math.max(6, innerWidth - box.right)}px`;
    dialog.style.top = `${clamp(box.bottom + 6, 6, innerHeight - dialog.offsetHeight - 8)}px`;
    change();
  };
  for (const control of dialog.querySelectorAll("[data-clock]")) {
    control.onclick = () => useClock(control.dataset.clock === "now");
  }
  function update(ms, now, canRewind) {
    current = ms;
    button.classList.toggle("current-light", now);
    const stamp = `${dateLabel(ms)} UTC`;
    if ($("#present-stamp") && now) $("#present-stamp").textContent = stamp;
    if (!dialog.matches(":popover-open")) return;
    const sun = sunAt(ms);
    $("#sun-utc").textContent = stamp;
    $("#sun-local").textContent = local.format(ms);
    $("#subsolar").textContent =
      `${Math.abs(sun.lat).toFixed(2)}°${sun.lat < 0 ? "S" : "N"}  ${Math.abs(sun.lon).toFixed(2)}°${sun.lon < 0 ? "W" : "E"}`;
    $("#time-source").hidden = !canRewind;
    for (const b of dialog.querySelectorAll("[data-clock]")) {
      const active = (b.dataset.clock === "now") === now;
      b.classList.toggle("active", active);
      b.setAttribute("aria-pressed", String(active));
    }
    computeAltitude();
  }
  return {
    update,
    destroy() {
      disposed = true;
      dialog.remove();
    },
  };
}
