// A calendar selection can start between samples or before the first retained
// week. Keep the replay clock independent of the local index into an orbit.
function orbitClock(orbits, sats, step) {
  const start = Date.parse(orbits.start);
  const tracks = sats.map(s => s.positions);
  let active;
  return time => {
    if (orbits.segments) {
      const segment = orbits.segments.find(s => s.start <= time && time <= s.end);
      if (!segment) return null;
      if (segment !== active) {
        active = segment;
        sats.forEach((s, i) => { s.positions = tracks[i].slice(segment.offset, segment.stop); });
      }
      return (time - segment.start) / step;
    }
    const index = (time - start) / step;
    return index >= 0 && index <= tracks[0].length - 1 ? index : null;
  };
}

// Interpolate the direction on a unit sphere to avoid longitude jumps at ±180°.
function orbitPosition(s, t) {
  if (Number.isInteger(t)) return s.positions[t];
  const i = Math.floor(t),
    a = s.positions[i],
    b = s.positions[i + 1] || a;
  const f = t - i;
  const xyz = ([lon, lat]) => [
    Math.cos(lat * RAD) * Math.cos(lon * RAD),
    Math.cos(lat * RAD) * Math.sin(lon * RAD),
    Math.sin(lat * RAD),
  ];
  const v = xyz(b),
    [x, y, z] = xyz(a).map((p, i) => p * (1 - f) + f * v[i]);
  return [
    Math.atan2(y, x) / RAD,
    Math.atan2(z, Math.hypot(x, y)) / RAD,
    a[2] * (1 - f) + f * b[2],
  ];
}

// The sub-satellite point is measured in Earth's rotating frame. Follow one
// mean orbital period at a time so the chart stays still as the dot advances.
function groundTrackPeriod(sat, stepMs) {
  const period = 86400000 / (sat.elements?.MEAN_MOTION * stepMs);
  return period > 0 && period <= sat.positions.length - 1 ? period : null;
}

// Align a full path to a period boundary, or to the last available sample at
// the end of the archive. Never extrapolate past the saved SGP4 positions.
function groundTrackStart(sat, frame, period) {
  return Math.min(Math.floor(frame / period) * period, sat.positions.length - 1 - period);
}

function orbitSamples(sat, start, end, subdivisions) {
  const points = [orbitPosition(sat, start)];
  for (let i = Math.floor(start * subdivisions) + 1; i / subdivisions < end; i++)
    points.push(orbitPosition(sat, i / subdivisions));
  if (end > start) points.push(orbitPosition(sat, end));
  return points;
}

// Frame a localized geosynchronous track around its observed extent. For
// global tracks keep the current spacecraft on the near side of Earth.
function orbitCenter(sat, frame, stepMs) {
  const [lon, lat] = orbitPosition(sat, frame);
  const period = groundTrackPeriod(sat, stepMs);
  if (period) {
    const start = groundTrackStart(sat, frame, period);
    const { coords, width } = groundTrackSegment(sat, start, period);
    if (width < 90) {
      const midpoint = (values) => (Math.min(...values) + Math.max(...values)) / 2;
      return [midpoint(coords.map(([y]) => y)), midpoint(coords.map(([, x]) => x))];
    }
  }
  return [lat, lon];
}

function orbitPath(sat, frame, stepMs, selected) {
  const period = groundTrackPeriod(sat, stepMs);
  // Show one orbit for slow satellites and the selection. Shorter arcs keep
  // crowded fleets legible. Both projections share these Earth-fixed samples.
  const full = period && (selected || period * stepMs >= 6 * 3600000);
  const start = full
    ? groundTrackStart(sat, frame, period)
    : Math.max(0, frame - 39 * 60000 / stepMs);
  const end = full
    ? start + period
    : Math.min(sat.positions.length - 1, frame + 30 * 60000 / stepMs);
  const subdivisions = period && period >= 100 ? 1 : selected ? 8 : 4;
  return {
    past: orbitSamples(sat, start, frame, subdivisions),
    future: orbitSamples(sat, frame, end, subdivisions),
  };
}

function groundTrackChart() {
  return `<details class="ground-track" open>
    <summary title="One modeled orbit relative to Earth. The dot shows the replay time. North is up and east is right.">
      Ground track <small>One orbit</small>${icon("chevron-down", 14)}
    </summary>
    <svg viewBox="0 0 264 116" role="img" aria-label="Ground position over one orbital period. North is up, east is right. The dot follows the replay clock.">
      <path class="track-grid"></path>
      <path class="track-line"></path>
      <circle class="track-dot" r="3.8"></circle>
    </svg>
    <small class="track-span"></small>
  </details>`;
}

function groundTrackSegment(sat, start, period) {
  // Sample the same spherical interpolation as the map. Dense samples near
  // polar turns matter on fast orbits. Keep the original spacing near GEO.
  const subdivisions = period < 100 ? 8 : 1;
  const unwrap = (lon, reference) => lon + 360 * Math.round((reference - lon) / 360);
  const coords = [];
  for (const [lon, lat] of orbitSamples(sat, start, start + period, subdivisions)) {
    coords.push([lat, unwrap(lon, coords.at(-1)?.[1] ?? lon)]);
  }

  // Equal angular scales avoid stretching a small east-west drift into a loop.
  const lats = coords.map(([lat]) => lat);
  const lons = coords.map(([, lon]) => lon);
  const west = Math.min(...lons), east = Math.max(...lons);
  const north = Math.max(...lats), south = Math.min(...lats);
  const width = east - west, height = north - south;
  const scale = Math.min(248 / width, 100 / height, 100 / 0.005);
  const x = (lon) => 132 + scale * (lon - (east + west) / 2);
  const y = (lat) => 58 - scale * (lat - (north + south) / 2);
  // Draw a grid with round steps in degrees and a scale appropriate to this orbit.
  const interval = 10 ** Math.floor(Math.log10(35 / scale));
  const spacing = [1, 2, 5, 10].find((n) => n * interval * scale >= 30) * interval * scale;
  let grid = "";
  for (let i = (x(0) % spacing + spacing) % spacing; i < 264; i += spacing)
    grid += `M${i.toFixed(1)} 0v116`;
  for (let i = (y(0) % spacing + spacing) % spacing; i < 116; i += spacing)
    grid += `M0 ${i.toFixed(1)}h264`;
  const path = coords.map(([lat, lon], i) =>
    `${i ? "L" : "M"}${x(lon).toFixed(2)} ${y(lat).toFixed(2)}`
  ).join("");
  return {
    start, coords, width, height, grid, path,
    locate(frame, lon, lat) {
      // A retrograde orbit can cover >360° in longitude. Pick the copy of
      // Earth from this time in the trace rather than the one nearest its center.
      const i = Math.floor(frame * subdivisions) - Math.floor(start * subdivisions);
      const reference = lons[Math.min(lons.length - 1, Math.max(i, 0))];
      return [x(unwrap(lon, reference)), y(lat)];
    },
  };
}

function mountGroundTrack(host, sat, stepMs) {
  const period = groundTrackPeriod(sat, stepMs);
  const marker = host.querySelector(".track-dot");
  let segment;
  return (frame, lon, lat) => {
    const start = groundTrackStart(sat, frame, period);
    if (segment?.start !== start) {
      segment = groundTrackSegment(sat, start, period);
      const { grid, path, width, height } = segment;
      host.querySelector(".track-grid").setAttribute("d", grid);
      host.querySelector(".track-line").setAttribute("d", path);
      const span = (degrees) => degrees.toFixed(degrees < 1 ? 3 : 1) + "°";
      const zoom = Math.max(width, height) < 10 ? "Zoomed · " : "Span · ";
      host.querySelector(".track-span").textContent =
        `${zoom}${span(width)} lon × ${span(height)} lat`;
    }
    const [x, y] = segment.locate(frame, lon, lat);
    marker.setAttribute("cx", x);
    marker.setAttribute("cy", y);
    return segment.coords;
  };
}
