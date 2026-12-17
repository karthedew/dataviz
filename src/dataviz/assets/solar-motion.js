// NOAA heliographic longitudes increase toward solar west. This apparent rate
// includes Earth's orbital motion. See "Solar rotation rate" in the NOAA glossary.
// https://repository.library.noaa.gov/view/noaa/66661/noaa_66661_DS1.pdf#page=56
function solarSynodicRate(lat) {
  return 13.39 - 2.7 * Math.sin(lat * Math.PI / 180) ** 2;
}

const solarDayMs = 86_400_000;

function solarRegionTracks(regions) {
  const tracks = new Map();
  for (const report of regions) {
    const ms = Date.parse(report.time);
    if (!report.id || !Number.isFinite(ms) ||
        !Number.isFinite(report.lat) || !Number.isFinite(report.lon)) continue;
    const id = String(report.id);
    if (!tracks.has(id)) tracks.set(id, { id, samples: [] });
    tracks.get(id).samples.push({ ms, report });
  }
  for (const track of tracks.values()) track.samples.sort((a, b) => a.ms - b.ms);
  return [...tracks.values()];
}

// Interpolate coordinates only. Keep spot counts, area and classification
// attached to the nearest dated measurement, choosing the earlier one on ties.
function solarRegionAt(track, ms) {
  if (!track || !Number.isFinite(ms)) return null;
  const { id, samples } = track;
  const i = samples.findIndex((s) => s.ms >= ms);
  const next = samples[i];
  const prev = i === -1 ? samples.at(-1) : samples[i - 1];
  let sample = next || prev;
  let lat, lon;
  if (prev && next && next.ms !== ms) {
    const span = next.ms - prev.ms;
    if (span > solarDayMs) return null;
    const f = (ms - prev.ms) / span;
    lat = prev.report.lat + f * (next.report.lat - prev.report.lat);
    lon = prev.report.lon + f * (next.report.lon - prev.report.lon);
    if (f <= 0.5) sample = prev;
  } else {
    // At either end, allow at most a day of estimated motion. Never wrap a
    // departing region around to the eastern limb or fill missing daily reports.
    const elapsed = ms - sample.ms;
    if (Math.abs(elapsed) > solarDayMs) return null;
    lat = sample.report.lat;
    lon = sample.report.lon + solarSynodicRate(lat) * elapsed / solarDayMs;
  }
  if (Math.abs(lat) > 90 || Math.abs(lon) > 90) return null;
  return { id, lat, lon, report: sample.report, estimated: sample.ms !== ms };
}

function solarFlareAt(event, ms, tracks) {
  const age = ms - Date.parse(event.peak);
  if (!Number.isFinite(age) || age < 0 ||
      !Number.isFinite(event.lat) || !Number.isFinite(event.lon)) return null;
  if (event.position_source === "region") {
    const center = solarRegionAt(tracks.find((t) => t.id === event.region), ms);
    return center && { lat: center.lat, lon: center.lon };
  }
  // Retain measured offsets from the region center for X-ray and optical reports.
  const lat = event.lat;
  const lon = event.lon + solarSynodicRate(lat) * age / solarDayMs;
  return Math.abs(lat) <= 90 && Math.abs(lon) <= 90 ? { lat, lon } : null;
}
