const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const context = vm.createContext({});
for (const file of ["replay.js", "storms.js", "globe.js"]) {
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets", file), "utf8"), context);
}
const { createStormClock, flashWindow, flashStyle, minuteCounts, orbitRadius } = context;
const minute = 60_000;
const start = Date.parse("2026-12-15T07:00:00Z");

for (const tail of [1, 5, 15, 60]) {
  test(`a ${tail}-minute tail appears at first event and expires at its exact boundary`, () => {
    const storm = { rows: [{ time: start }] };
    const count = (offset) => flashWindow(storm, start + offset, tail).active.length;
    assert.equal(count(-1), 0);
    assert.equal(count(0), 1);
    assert.equal(count(tail * minute - 1), 1);
    assert.equal(count(tail * minute), 0);
  });
}

test("scrubbing preserves ties and recomputes the last minute independently of the tail", () => {
  const storm = { rows: [0, minute, minute, 2 * minute].map((ms, id) => ({ time: start + ms, id })) };
  function seek(ms, tail) {
    const { active, lastMinute } = flashWindow(storm, start + ms, tail);
    return [Array.from(active, (r) => r.id), lastMinute];
  }
  assert.deepEqual(seek(2 * minute, 5), [[0, 1, 2, 3], 1]);
  assert.deepEqual(seek(minute, 5), [[0, 1, 2], 2]);
  assert.deepEqual(seek(minute, 1), [[1, 2], 2]);
  assert.deepEqual(seek(minute - 1, 1), [[0], 1]);
  assert.deepEqual(seek(3 * minute, 15), [[0, 1, 2, 3], 0]);
});

test("minute bins include their start, ties, silent gaps and a partial final minute", () => {
  const rows = [0, minute - 1, minute, minute, 3 * minute].map((ms) => ({ time: start + ms }));
  const bins = minuteCounts({ rows, start, end: start + 3.5 * minute });
  assert.deepEqual(Array.from(bins), [2, 2, 0, 1]);
});

test("flash age colors and opacity follow the timeline independently of display pulses", () => {
  const fresh = flashStyle(0, 5, 0);
  const halfway = flashStyle(2.5 * minute, 5);
  assert.equal(fresh.pulse, 1);
  assert.equal(halfway.pulse, 0);
  assert.ok(halfway.opacity < fresh.opacity && halfway.radius < fresh.radius);
  assert.notEqual(halfway.color, fresh.color);
  assert.equal(halfway.opacity, flashStyle(30 * minute, 60).opacity);
  assert.equal(halfway.color, flashStyle(2.5 * minute, 5, 0).color);
  assert.equal(flashStyle(0, 5).pulse, 0);
});

function playback(offsets, speed) {
  const rows = offsets.map((ms) => ({ time: start + ms }));
  const storm = { start, end: start + 60 * minute, rows };
  const clock = createStormClock(speed);
  clock.choose(storm, 0);
  clock.seek(start);
  clock.setPlaying(true, 0);
  const pulse = (i) => clock.style(rows[i], 5).pulse;
  return { clock, storm, pulse };
}

test("the clock defaults to 60× and respects a supplied 30× speed", () => {
  assert.equal(createStormClock().speed, 60);
  assert.equal(createStormClock(30).speed, 30);
});

for (const speed of [1, 5, 15, 30, 60, 120, 240]) {
  test(`at ${speed}× only arrivals pulse, fading once over 1.2 display seconds`, () => {
    const { clock, pulse } = playback([0, speed * 50, speed * 100, speed * 100], speed);
    clock.advance(100);
    assert.equal(pulse(0), 0);
    assert.ok(pulse(1) > 0 && pulse(1) < 1);
    assert.equal(pulse(2), 1);
    assert.equal(pulse(3), 1);
    for (let now = 200; now <= 1300; now += 100) {
      const previous = pulse(2);
      clock.advance(now);
      assert.equal(clock.time, start + now * speed);
      assert.ok(pulse(2) < previous);
      if (now === 700) assert.equal(pulse(2), 0.5);
    }
    assert.equal(pulse(2), 0);
  });
}

test("a short tail removes even an unexpired pulse at its exact boundary", () => {
  const { storm, clock, pulse } = playback([2400], 240);
  clock.advance(110);
  clock.advance(259);
  assert.equal(flashWindow(storm, clock.time, 1).active.length, 1);
  clock.advance(260);
  assert.ok(pulse(0) > 0);
  assert.equal(flashWindow(storm, clock.time, 1).active.length, 0);
});

test("a slow frame expires the display pulse while bounding the data jump", () => {
  const { clock, pulse } = playback([6000, 15_000, 15_001]);
  clock.advance(100);
  clock.advance(2100);
  assert.equal(clock.time, start + 15_000);
  assert.equal(pulse(0), 0);
  assert.equal(pulse(1), 1);
  assert.equal(pulse(2), 0);
});

test("pausing freezes pulses and a speed change keeps the elapsed display age", () => {
  const { clock, pulse } = playback([6000, 24_000]);
  clock.advance(100);
  clock.setPlaying(false, 100);
  clock.advance(10_000);
  assert.equal(clock.time, start + 6000);
  assert.equal(pulse(0), 1);
  clock.setPlaying(true, 10_000);
  clock.setSpeed(120, 10_100);
  assert.equal(clock.time, start + 12_000);
  clock.advance(10_200);
  assert.equal(clock.time, start + 24_000);
  assert.ok(pulse(0) < 1);
  assert.equal(pulse(1), 1);
  for (let now = 10_300; now <= 10_600; now += 100) clock.advance(now);
  assert.equal(pulse(0), 0.5);
});

test("scrubs, region changes and loops never replay a whole tail as fresh", () => {
  const { clock, storm, pulse } = playback([0, 500, 6000, 12_000]);
  clock.advance(100);
  assert.equal(pulse(2), 1);
  clock.seek(start + 12_000);
  assert.equal(pulse(2), 0);
  assert.equal(pulse(3), 0);
  clock.seek(start);
  clock.advance(200);
  assert.equal(pulse(2), 1);
  clock.choose({ ...storm }, 300);
  assert.equal(pulse(2), 0);
  clock.advance(400);
  assert.equal(pulse(3), 1);
  clock.seek(storm.end - 5000);
  clock.advance(500);
  assert.equal(clock.time, start + 1000);
  assert.ok(pulse(0) > 0 && pulse(1) > pulse(0));
  assert.equal(pulse(2), 0);
  assert.equal(pulse(3), 0);
});

test("true orbital radii preserve altitude in km, compact mode lifts LEO and compresses GEO", () => {
  for (const km of [0, 440, 839, 35786]) {
    assert.ok(Math.abs((orbitRadius(km, true) - 1) * 6378.137 - km) < 1e-9);
  }
  assert.equal(orbitRadius(0, false), 1);
  assert.ok(orbitRadius(440, false) > orbitRadius(440, true));
  assert.equal(orbitRadius(35786, false), 1.41);
});
