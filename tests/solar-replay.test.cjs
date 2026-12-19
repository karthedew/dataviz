const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const data = require("../data/solar_events.json");
const ctx = vm.createContext({});
for (const file of ["globe", "replay", "solar-motion", "solar-disk", "solar-replay"])
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/" + file + ".js"), "utf8"), ctx);

const hour = 3600000;
const period = ctx.solarReplayWindow(data, data.events.slice().reverse(), "");
const tracks = ctx.solarRegionTracks(data.regions);
const clockFor = (window, speed = 2) => {
  const clock = ctx.createEventClock(speed * 3600, 1750);
  clock.choose(window, 0);
  return clock;
};
test("solar playback clips partial UTC days, including days without flares", () => {
  assert.equal(period.end - period.start, 168 * hour);
  assert.equal(period.rows.length, data.events.length);
  assert.ok(period.rows.every((r, i) => !i || period.rows[i - 1].time <= r.time));
  const first = ctx.solarReplayWindow(data, data.events, data.start.slice(0, 10));
  assert.equal(first.start, period.start);
  assert.equal(first.end % (24 * hour), 0);
  const quiet = ctx.solarReplayWindow(data, [], data.end.slice(0, 10));
  assert.equal(quiet.end, period.end);
  const frame = ctx.solarReplayFrame(quiet, tracks, clockFor(quiet), 6);
  assert.equal(frame.recent.length, 0);
  assert.equal(frame.latest, undefined);
  assert.ok(frame.regions.length > 0);
});
test("no peak appears early, a seek restores the tail, and unlocated peaks stay off the disk", () => {
  const clock = clockFor(period);
  for (const { event, time } of period.rows) {
    clock.seek(time - 1);
    assert.notEqual(ctx.solarReplayFrame(period, tracks, clock, 6).latest, event);
    clock.seek(time);
    const frame = ctx.solarReplayFrame(period, tracks, clock, 6);
    assert.ok(frame.recent.some((r) => r.event === event));
    assert.equal(frame.pins.some((p) => p.event === event), event.location != null);
    assert.ok(frame.pins.every((p) => p.pulse === 0));
    clock.seek(time + hour);
    assert.ok(!ctx.solarReplayFrame(period, tracks, clock, 1).recent.some((r) => r.event === event));
  }
});
test("a limb flare crossed between frames finishes its display pulse before disappearing", () => {
  const {time, event} = period.rows.find((r) => r.event.lon === 90 && !r.event.region);
  for (const speed of [0.5, 1, 2, 4, 8]) {
    const clock = clockFor(period, speed);
    const pin = () => ctx.solarReplayFrame(period, tracks, clock, 24).pins.find((p) => p.event === event);
    clock.seek(time - 50 * speed * 3600);
    clock.setPlaying(true, 0);
    clock.advance(100);
    assert.equal(pin().location.lon, 90);
    assert.ok(pin().pulse > 0.9);
    clock.setPlaying(false, 100);
    clock.advance(8100);
    assert.ok(pin().pulse > 0.9);
    clock.setPlaying(true, 8100);
    for (let now = 8200; now <= 9800; now += 100) clock.advance(now);
    assert.equal(pin(), undefined);
  }
});
test("looping clears old flares and updates the current regions", () => {
  const clock = clockFor(period);
  clock.seek(period.end - 400);
  clock.setPlaying(true, 0);
  clock.advance(100);
  const frame = ctx.solarReplayFrame(period, tracks, clock, 24);
  assert.ok(clock.time < period.start + hour);
  assert.equal(frame.latest, undefined);
  assert.equal(frame.pins.length, 0);
  assert.ok(frame.regions.length > 0);
});
