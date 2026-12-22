// Solar disk replay and the original forecast/activity report elements.
// The legacy algorithms are injected; they also remain usable by the weekly atlas.
function workspaceSolar({ Component, esc, count, onPick, stepThrough, press }, library) {
  const { solarReplayWindow, createEventClock, solarPulseMs, solarRegionTracks,
    createSolarSurface, solarReplayFrame, solarReportRenderers, solarReportStyle } = library;
  // The orthographic projection of assets/solar-disk.js, north up and west right.
  class Disk extends Component {
    draw() {
      this.stopReplay();
      this.sizes?.disconnect();
      // A rebuilt clock must seek even when the selected ID stayed the same.
      this.shownFlare = undefined;
      this.motionMarks = new Map();
      const { pins, hidden, replay } = this.view, rad = Math.PI / 180;
      const events = new Map(replay?.events.map(event => [event.id, event]) ?? []);
      this.places = new Map();
      const marks = pins.map(([id, lat, lon]) => {
        const x = 50 + 50 * Math.cos(lat * rad) * Math.sin(lon * rad), y = 50 - 50 * Math.sin(lat * rad);
        const place = `${lat} ${lon}`;
        this.places.set(place, [...(this.places.get(place) ?? []), id]);
        const where = `${lat < 0 ? "S" : "N"}${Math.abs(lat)} ${lon < 0 ? "E" : "W"}${Math.abs(lon)}`;
        const event = events.get(id), proxy = event?.position_source === "region";
        const label = event ? `${event.class} flare · ${event.peak} · ${proxy ? "Region center proxy" : "Flare position"}` : id;
        return `<g class="mark" role="button" tabindex="0" data-id="${esc(id)}" data-place="${place}" data-position="${proxy ? "region" : "event"}" aria-label="${esc(label)}, ${where}">
          <title>${esc(label)} · ${where}</title><circle class="hit" cx="${x}" cy="${y}" r="4"/><circle class="selection-ring" cx="${x}" cy="${y}" r="2"/><circle class="dot" cx="${x}" cy="${y}" r="1"/></g>`;
      });
      const arcs = [-60, -30, 0, 30, 60].map((a) => {
        const r = 50 * Math.sin(a * rad), half = 50 * Math.cos(a * rad);
        return `<ellipse cx="50" cy="50" rx="${Math.abs(r)}" ry="50"/><path d="M${50 - half} ${50 - r}H${50 + half}"/>`;
      });
      const total = pins.length + hidden;
      this.content(`<p class="note unavailable" hidden></p>${replay ? `<div class="bar solar-tools"><button class="solar-mode">All flares</button><button class="solar-grid" aria-pressed="false">Grid</button></div>` : ""}<div class="plot"><svg viewBox="-7 -7 114 114" role="group" aria-label="Positions on the Sun">
        <defs>
          <radialGradient id="ci-sun-surface">
            <stop offset="0" stop-color="#ffc764"/><stop offset=".45" stop-color="#ffae48"/>
            <stop offset=".77" stop-color="#ff8922"/><stop offset=".98" stop-color="#dc440c"/>
            <stop offset="1" stop-color="#ffb943"/>
          </radialGradient>
          <filter id="ci-sun-glow" x="-20%" y="-20%" width="140%" height="140%">
            <feGaussianBlur stdDeviation="2.2"/>
          </filter>
          <radialGradient id="ci-sunspot" cx="45%" cy="47%">
            <stop offset="20%" stop-color="#160f0c"/><stop offset="40%" stop-color="#4d1c0b"/>
            <stop offset="56%" stop-color="#822f04be"/><stop offset="73%" stop-color="#ffcd7280"/>
            <stop offset="100%" stop-color="#ffcd7200"/>
          </radialGradient>
          <radialGradient id="ci-flare-flash" r="70.71%">
            <stop offset="6%" stop-color="#fff"/>
            <stop offset="15%" stop-color="#fffed6" stop-opacity=".96"/>
            <stop offset="43%" stop-color="#ffe373" stop-opacity=".47"/>
            <stop offset="70%" stop-color="#ff9212" stop-opacity="0"/>
          </radialGradient>
        </defs>
        <circle class="sun-glow" cx="50" cy="50" r="50" fill="#fe821d" filter="url(#ci-sun-glow)"/>
        <circle class="sun" cx="50" cy="50" r="50"/>
        <circle class="sun-surface" cx="50" cy="50" r="50" fill="url(#ci-sun-surface)"/>
        ${replay ? '<foreignObject x="0" y="0" width="100" height="100"><canvas xmlns="http://www.w3.org/1999/xhtml" class="solar-texture" aria-hidden="true"></canvas></foreignObject>' : ""}
        <g class="sky" ${replay ? "hidden" : ""}>${arcs.join("")}</g>
        <text x="50" y="-2">N</text><text x="50" y="105.5">S</text><text x="-4" y="51.5">E</text><text x="104" y="51.5">W</text>
        <g class="solar-regions"></g><g class="solar-motion"></g><g class="solar-reported" ${replay ? "hidden" : ""}>${marks.join("")}</g></svg></div>
        <p class="note solar-caption">${count(pins.length)} of ${count(total)} on the disk${hidden ? `. ${count(hidden)} without a visible position` : ""}</p>
        ${replay ? `<div class="solar-legend"><span><i aria-hidden="true"></i>Flare position</span><span><i class="proxy" aria-hidden="true"></i>Region center proxy</span>
          <details class="solar-guide"><summary>Map guide</summary><div class="guide-content">
            <p>Solar north is up; west is to the right. The grid marks 30° steps on an equator-on schematic.</p>
            <p>Solid dots are reported flare coordinates, including optical counterparts. Rings use a linked active region's daily center when flare coordinates are unavailable; these positions are approximate.</p>
            <p>All flares shows positions at their observation times. Select a shared marker again to cycle through events. The catalog also includes unlocated flares and events beyond the limb.</p>
            <p>Replay moves active regions between daily NOAA reports, estimating rotation for up to 24 hours at each end. Dark spots show reported sunspot groups; outlines indicate zero or missing spot counts. The surface and marker sizes are illustrative.</p>
            <p>Timeline spikes mark X-ray peaks, scaled by flare strength. The shaded window is the chosen flare tail, a display setting independent of flare duration. Select a catalog row to jump to its peak.</p>
          </div></details></div>` : ""}
        ${replay ? `<div class="solar-controls"><div class="bar">
          <button class="solar-restart" aria-label="Restart solar replay">↶</button>
          <button class="solar-play" aria-label="Play solar replay">Play</button>
          <output class="solar-clock" aria-live="off"></output>
          <label>Speed<select class="solar-rate" aria-label="Solar replay speed"><option value=".5">30m/s</option><option value="1">1h/s</option><option value="2" selected>2h/s</option><option value="4">4h/s</option><option value="8">8h/s</option></select></label>
          <label>Tail<select class="solar-tail" aria-label="Flare tail"><option value="1">1h</option><option value="3">3h</option><option value="6" selected>6h</option><option value="12">12h</option><option value="24">24h</option></select></label>
        </div><div class="solar-seek"><div class="solar-track" aria-hidden="true"><div class="solar-spikes"></div><div class="solar-window"></div></div>
          <input class="solar-time" type="range" min="0" step="60000" aria-label="Solar replay time in UTC"></div><div class="solar-dates" aria-hidden="true"></div></div>` : ""}`);
      const svg = this.$("svg");
      onPick(svg, ".mark", (id) => this.pick(id));
      stepThrough(this, svg);
      svg.addEventListener("focusin", (event) => {
        // Keep a keyboard user's target stationary while they inspect or pick it.
        const mark = event.target.closest(".mark");
        if (this.replay?.clock.playing && mark?.parentNode === this.$(".solar-motion"))
          this.playReplay(false);
      });
      if (replay) this.startReplay(replay);
      this.sizes ??= new ResizeObserver(() => this.sizeMarkers());
      this.sizes.observe(svg);
      this.sizeMarkers();
    }
    sizeMarkers() {
      // Positions use solar coordinates; marker sizes match the original report's
      // CSS pixels even when a notebook gives the Sun more space.
      const svg = this.$("svg"), matrix = svg.getScreenCTM();
      const pixel = matrix && 1 / Math.hypot(matrix.a, matrix.b);
      if (!Number.isFinite(pixel) || pixel <= 0) return;
      this.solarPixel = pixel;
      svg.style.setProperty("--ci-solar-pixel", `${pixel}px`);
      if (this.replay) this.paintReplay();
    }
    startReplay(data) {
      const period = solarReplayWindow(data, data.events, "");
      const clock = createEventClock(2 * 3600, solarPulseMs);
      clock.choose(period, performance.now());
      this.replay = { data, period, clock, tracks: solarRegionTracks(data.regions), active: true,
        surface: createSolarSurface(this.$("canvas")), reduced: matchMedia("(prefers-reduced-motion: reduce)").matches };
      const slider = this.$(".solar-time");
      const span = period.end - period.start;
      slider.max = span;
      // Match the original timeline's relative flare strength and UTC date scale.
      const strength = event => {
        const match = /^([ABCMX])(\d+(?:\.\d+)?)$/.exec(event.class);
        return match ? Number(match[2]) * 10 ** "ABCMX".indexOf(match[1]) : 0;
      };
      const peak = Math.max(1, ...period.rows.map(row => strength(row.event)));
      this.$(".solar-spikes").innerHTML = period.rows.map(row =>
        `<i style="left:${100 * (row.time - period.start) / span}%;height:${18 + 82 * Math.sqrt(strength(row.event) / peak)}%"></i>`).join("");
      const short = span < 2 * 86400000, ticks = short ? 4 : Math.min(7, Math.ceil(span / 86400000));
      const date = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
      this.$(".solar-dates").innerHTML = Array.from({ length: ticks + 1 }, (_, i) => {
        const time = period.start + span * i / ticks;
        return `<span style="left:${100 * i / ticks}%">${short ? new Date(time).toISOString().slice(11, 16) : date.format(time)}</span>`;
      }).join("");
      slider.oninput = () => this.seekReplay(period.start + Number(slider.value));
      this.$(".solar-play").onclick = () => this.playReplay(!clock.playing);
      this.$(".solar-restart").onclick = () => { this.seekReplay(period.start); this.playReplay(true); };
      this.$(".solar-rate").onchange = (e) => clock.setSpeed(Number(e.target.value) * 3600, performance.now());
      this.$(".solar-tail").onchange = () => this.paintReplay();
      this.$(".solar-mode").onclick = () => {
        this.playReplay(false);
        this.replay.active = !this.replay.active;
        this.paintReplay();
      };
      this.$(".solar-grid").onclick = (e) => {
        const grid = this.$(".sky");
        const hidden = grid.hasAttribute("hidden");
        grid.toggleAttribute("hidden", !hidden);
        e.currentTarget.setAttribute("aria-pressed", String(hidden));
      };
      this.paintReplay();
    }
    playReplay(on) {
      const r = this.replay;
      if (!r) return;
      cancelAnimationFrame(this.animation);
      if (on) r.active = true;
      r.clock.setPlaying(on, performance.now());
      const button = this.$(".solar-play");
      button.textContent = on ? "Pause" : "Play";
      button.setAttribute("aria-label", (on ? "Pause" : "Play") + " solar replay");
      this.paintReplay();
      const tick = (now) => {
        if (!this.replay || !r.clock.playing) return;
        r.clock.advance(now);
        this.paintReplay(true);
        this.animation = requestAnimationFrame(tick);
      };
      if (on) this.animation = requestAnimationFrame(tick);
    }
    seekReplay(time) {
      this.playReplay(false);
      this.replay.active = true;
      this.replay.clock.seek(time);
      this.paintReplay();
    }
    paintReplay(publish = false) {
      const r = this.replay;
      if (!r) return;
      const { clock, active, period } = r;
      const state = solarReplayFrame(period, r.tracks, clock, Number(this.$(".solar-tail").value));
      const point = ({ lat, lon }) => [50 + 50 * Math.cos(lat * Math.PI / 180) * Math.sin(lon * Math.PI / 180), 50 - 50 * Math.sin(lat * Math.PI / 180)];
      r.surface.draw(r.reduced ? 0 : (clock.time - period.start) / 86400000);
      this.$(".solar-reported").toggleAttribute("hidden", active);
      this.$(".solar-motion").toggleAttribute("hidden", !active);
      this.$(".solar-regions").toggleAttribute("hidden", !active);
      this.$(".solar-mode").textContent = active ? "All flares" : "Replay";
      this.$(".solar-regions").innerHTML = state.regions.map((region) => {
        const [x, y] = point(region);
        const radius = (9 + Math.sqrt(region.report.area || 0) * .55) / 2 * (this.solarPixel ?? 1);
        return `<ellipse class="solar-region${region.report.spots > 0 ? "" : " quiet"}" cx="${x}" cy="${y}" rx="${radius * Math.max(.42, Math.cos(region.lon * Math.PI / 180))}" ry="${radius}"><title>NOAA region ${esc(region.id)} · ${region.estimated ? "Estimated" : "Reported"} center</title></ellipse>`;
      }).join("");
      const visible = new Set();
      for (const { event, location, pulse, fade } of state.pins) {
        visible.add(event.id);
        const [x, y] = point(location), flare = r.reduced || !clock.playing ? 0 : pulse;
        let mark = this.motionMarks.get(event.id);
        if (!mark) {
          mark = document.createElementNS("http://www.w3.org/2000/svg", "g");
          const proxy = event.position_source === "region", position = proxy ? "Region center proxy" : "Flare position";
          for (const [name, value] of Object.entries({ class: "mark", role: "button", tabindex: "0", "data-id": event.id,
            "data-position": proxy ? "region" : "event", "aria-label": `${event.class} flare ${event.peak} · ${position}` })) mark.setAttribute(name, value);
          mark.innerHTML = `<title>${esc(event.class)} flare · ${esc(event.peak)} · ${position}</title><circle class="solar-pulse"/><circle class="solar-flash"/><circle class="hit" r="4"/><circle class="selection-ring" r="2"/><circle class="dot" r="1"/>`;
          this.$(".solar-motion").append(mark);
          this.motionMarks.set(event.id, mark);
        }
        for (const circle of mark.querySelectorAll("circle")) {
          circle.setAttribute("cx", x);
          circle.setAttribute("cy", y);
        }
        const ring = mark.querySelector(".solar-pulse");
        ring.setAttribute("r", (12 + (1 - flare) * 19) * (this.solarPixel ?? 1));
        ring.setAttribute("opacity", flare);
        // Match the original report's 70px radiant core and expanding halo.
        // Both fade in display time, independently of the solar replay speed.
        const flash = mark.querySelector(".solar-flash");
        flash.setAttribute("r", 35 * (this.solarPixel ?? 1));
        flash.setAttribute("opacity", flare);
        mark.setAttribute("opacity", Math.max(flare, 1 - .65 * fade));
      }
      for (const [id, mark] of this.motionMarks) if (!visible.has(id)) {
        mark.remove();
        this.motionMarks.delete(id);
      }
      const when = new Date(clock.time).toISOString().replace("T", " ").slice(0, 16) + " UTC";
      this.$(".solar-clock").textContent = when;
      this.$(".solar-time").value = clock.time - period.start;
      this.$(".solar-time").setAttribute("aria-valuetext", when);
      const span = period.end - period.start, pct = 100 * (clock.time - period.start) / span;
      const width = Math.min(pct, 100 * Number(this.$(".solar-tail").value) * 3600000 / span);
      this.$(".solar-window").style.left = `${pct - width}%`;
      this.$(".solar-window").style.width = `${width}%`;
      this.$(".solar-seek").dataset.active = String(active);
      this.$(".solar-caption").textContent = active
        ? `${state.regions.length} active regions · ${state.recent.length} flare peaks in tail · Estimated motion; illustrative surface`
        : `${this.view.pins.length} of ${this.view.pins.length + this.view.hidden} flares on disk · Positions at observation time · Schematic`;
      if (publish && r.latest !== state.latest?.id) {
        r.latest = state.latest?.id;
        this.replaySelecting = true;
        this.store.select(this, r.latest ?? null);
        this.replaySelecting = false;
      }
      if (active) this.store.move(clock.time);
      press(this, this.store.state(this));
    }
    stopReplay() {
      cancelAnimationFrame(this.animation);
      this.replay?.surface.destroy();
      this.replay = null;
    }
    disconnectedCallback() {
      this.sizes?.disconnect();
      this.stopReplay();
      this.drawn = null;
      super.disconnectedCallback();
    }
    show(s) {
      super.show(s);
      this.$(".unavailable").textContent = this.missing(s);
      this.$(".unavailable").hidden = !this.missing(s);
      if (this.replay && s.id !== this.shownFlare) {
        this.shownFlare = s.id;
        const event = this.replay.data.events.find((row) => row.id === s.id);
        if (event && !this.replaySelecting && this.replay.active) this.seekReplay(Date.parse(event.peak));
      }
      press(this, s);
    }
  }

  // Solar reports use the same renderers as the original dashboard. Their DOM
  // queries and controls belong to this component, not to the surrounding page.
  class SpaceWeatherForecast extends Component {
    draw() {
      const { kp, forecast } = this.view;
      const reports = solarReportRenderers((selector) => this.$(selector));
      this.content(`<style>${solarReportStyle}</style>${kp?.days?.length
        ? reports.forecastWeek(kp.days, { days: [], ...forecast })
        : '<p class="note">No published Kp outlook for this snapshot.</p>'}`);
    }
  }

  class PlanetaryKp extends Component {
    draw() {
      const { kp } = this.view;
      const reports = solarReportRenderers((selector) => this.$(selector));
      this.content(`<style>${solarReportStyle}</style>${kp
        ? reports.planetaryKp(kp)
        : '<p class="note">No planetary Kp observations for this snapshot.</p>'}
        <div class="kp-sources" hidden>
          <p>Measured Kp covers completed three-hour intervals. The three-day forecast retains its published three-hour intervals where available; older snapshots contain daily maxima. The 27-day outlook reports daily maxima. Overlapping products remain separate.</p>
          <p>G1–G5 mark NOAA geomagnetic storm levels. The cutoff marks this snapshot's boundary; it is not the current wall-clock time.</p>
          <a href="https://www.swpc.noaa.gov/products/planetary-k-index" target="_blank" rel="noopener noreferrer">NOAA planetary Kp</a>
        </div>`);
      const sources = this.$("#sd-sources");
      if (sources) {
        sources.setAttribute("aria-expanded", "false");
        sources.onclick = () => {
          const body = this.$(".kp-sources");
          body.hidden = !body.hidden;
          sources.setAttribute("aria-expanded", String(!body.hidden));
        };
      }
    }
  }

  class SolarActivity extends Component {
    draw() {
      const { events, wind } = this.view;
      const reports = solarReportRenderers((selector) => this.$(selector));
      this.content(`<style>${solarReportStyle}</style>${reports.solarPlots(events, wind)}`);
      if (wind) reports.mountSolarWind(wind);
    }
  }
  return { disk: Disk, "space-weather-forecast": SpaceWeatherForecast, "planetary-kp": PlanetaryKp, "solar-activity": SolarActivity };
}
