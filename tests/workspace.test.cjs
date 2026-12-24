const assert = require("node:assert/strict");
const workspaceScript = require("./helpers/workspace-runtime.cjs");
const test = require("node:test");
const vm = require("node:vm");

const script = workspaceScript();

function setup() {
  const context = vm.createContext({ clearTimeout, setTimeout, Date });
  vm.runInContext(script, context);
  const ci = context.ciWorkspace, written = [], shared = [];
  const committed = new ci.Committed({
    write: (record, message) => written.push(JSON.parse(message(record))),
    share: values => shared.push({ ...values }),
  });
  return { ...ci, committed, store: new ci.Store(committed), written, shared };
}
const spec = (seq, ids = ["a", "b"], extra = {}) => ({
  name: "flare", version: "1", scope: `s${seq}`, seq, ids, requested: null, status: "empty", ...extra,
});
function view(store, spec, extra = {}) {
  const seen = [], times = [];
  const v = { spec, ranges: [], show: s => seen.push(s && { id: s.id, status: s.status }), time: t => times.push(t), ...extra };
  store.join(v);
  return Object.assign(v, { seen, times, now: () => seen.at(-1) });
}

test("one pick reaches every view and Python once, without an echo", () => {
  const { store, written, shared } = setup();
  const table = view(store, spec(1)), chart = view(store, spec(1));
  // A view that tries to select what it was shown must not start a loop.
  const echo = view(store, spec(1), { show(s) { if (s?.id) store.select(this, s.id); } });
  assert.equal(store.select(table, "b"), true);
  assert.deepEqual(chart.now(), { id: "b", status: "selected" });
  assert.deepEqual(written, [{ v: 1, name: "flare", scope: "s1", revision: 1, id: "b" }]);
  assert.deepEqual(shared, [{ flare: "b", "flare.v": "1" }]);
  const shown = chart.seen.length;
  assert.equal(store.select(chart, "b"), false);
  assert.equal(chart.seen.length, shown);
  assert.equal(store.select(echo, null), true);
  assert.equal(written.length, 2);
  assert.deepEqual(shared.at(-1), { flare: null, "flare.v": null });
});

test("unknown IDs and views of older data cannot select", () => {
  const { store, written } = setup();
  const old = view(store, spec(1));
  assert.equal(store.select(old, "z"), false);
  view(store, spec(2));
  assert.equal(store.select(old, "a"), false);
  store.declare(spec(1, ["z"])); // a stale declaration
  assert.equal(store.state(old).scope, "s2");
  assert.equal(written.length, 0);
});

test("new data keeps a present ID and clears anything else", () => {
  for (const [next, kept] of [
    [spec(2, ["b"]), true],
    [spec(2, ["a"]), false],
    [spec(2, ["a", "b"], { version: "2" }), false],
  ]) {
    const { store, written, shared } = setup();
    const first = view(store, spec(1));
    store.select(first, "b");
    const changed = view(store, next);
    assert.deepEqual(changed.now(), kept ? { id: "b", status: "selected" } : { id: null, status: "empty" });
    assert.deepEqual(first.now(), changed.now());
    assert.equal(shared.length, kept ? 1 : 2);
    // Python's new control starts empty, so only a kept ID needs another write.
    assert.equal(written.length, kept ? 2 : 1);
    if (kept) assert.deepEqual([written[1].scope, written[1].revision, written[1].id], ["s2", 2, "b"]);
  }
});

test("a deep link applies once and a missing one is never replaced", () => {
  const { store, written, shared } = setup();
  const link = { requested: "gone", status: "unavailable" };
  const v = view(store, spec(1, ["a"], link));
  assert.deepEqual(v.now(), { id: "gone", status: "unavailable" });
  assert.deepEqual([written.length, shared.length], [0, 0]);
  store.select(v, "a");
  const later = view(store, spec(2, ["a", "gone"], { requested: "gone", status: "selected" }));
  assert.deepEqual(later.now(), { id: "a", status: "selected" });
  assert.equal(written.at(-1).id, "a");
});

test("a choice that a new time range dropped leaves the address once", () => {
  const { store, written, shared } = setup();
  const v = view(store, spec(1, ["a"], { dropped: true }));
  view(store, spec(1, ["a"], { dropped: true }));
  assert.deepEqual(v.now(), { id: null, status: "empty" });
  assert.deepEqual(shared, [{ flare: null, "flare.v": null }]);
  assert.equal(written.length, 0);
  // A rerun of the same page keeps whatever was chosen since.
  store.select(v, "a");
  view(store, spec(2, ["a"], { dropped: true }));
  assert.deepEqual(v.now(), { id: "a", status: "selected" });
  assert.equal(shared.length, 2);
});

test("an ID linked with another data version can still be chosen by hand", () => {
  const { store } = setup();
  const v = view(store, spec(1, ["a"], { requested: "a", status: "unavailable" }));
  assert.equal(store.select(v, "a"), true);
  assert.deepEqual(v.now(), { id: "a", status: "selected" });
});

test("workspaces agree on the choice but keep their own cursor and brush", () => {
  const { committed, store, Store } = setup();
  const other = new Store(committed);
  const here = view(store, spec(1)), there = view(other, spec(1));
  store.select(here, "a");
  store.move(5);
  store.brush([1, 2]);
  assert.deepEqual(there.now(), { id: "a", status: "selected" });
  assert.deepEqual([other.cursor, other.preview], [null, null]);
  // A rebuilt workspace continues from what Python was told.
  store.leave(here);
  assert.deepEqual(view(new Store(committed), spec(1)).now(), { id: "a", status: "selected" });
});

test("removing the hovered chart releases its temporary cursor for the remaining views", () => {
  const { store } = setup();
  const chart = view(store, spec(1)), other = view(store, spec(1));
  store.move(5);
  store.hover(10, chart);
  assert.equal(other.times.at(-1), 10);
  store.leave(chart);
  assert.equal(other.times.at(-1), 5);
  store.move(15);
  assert.equal(other.times.at(-1), 15);
});

test("every workspace moves its own cursor to a new choice once", () => {
  const { committed, store, Store } = setup();
  const marking = shown => ({ show(s) { if (s.status === "selected") shown.point(s, s.id === "a" ? 10 : 20); } });
  const other = new Store(committed);
  const here = view(store, spec(1), marking(store));
  view(store, spec(1), marking(store)); // a second chart in the same workspace
  view(other, spec(1), marking(other));
  store.select(here, "a");
  assert.deepEqual([store.cursor, other.cursor], [10, 10]);
  // The cursor is free to move, also when the same data is declared again.
  store.move(15);
  view(store, spec(2), marking(store));
  assert.deepEqual([store.cursor, other.cursor], [15, 10]);
  // A workspace in a tab that opens again is new, but the choice is not.
  const later = new Store(committed);
  view(later, spec(2), marking(later));
  assert.equal(later.cursor, 10);
  store.select({ spec: spec(2) }, "b");
  assert.deepEqual([store.cursor, other.cursor, later.cursor], [20, 20, 20]);
});

test("Python gets a choice although its tab closes, without a false alarm", t => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
  const { Committed, Store, Writer } = setup();
  // Small steps, because each look plans the next one.
  const pass = ms => { for (let i = 0; i < ms; i += 50) t.mock.timers.tick(50); };
  const typed = [];
  let mounted = true, control = { value: "" };
  const writer = new Writer({
    find: () => (mounted ? control : undefined),
    type: (input, value) => { typed.push(value); input.value = value; return true; },
    changed: () => committed.publish(),
  });
  const committed = new Committed({ write: (r, message) => writer.write(r, message), share() {} });
  const store = new Store(committed), v = view(store, spec(1)), record = store.state(v);

  store.select(v, "a");
  pass(50);
  assert.equal(typed.length, 1);
  store.leave(v);
  mounted = false;
  pass(60_000);
  assert.ok(!record.trouble);
  mounted = true;
  store.join(v);
  pass(500);
  assert.equal(control.value, typed[0]);
  assert.ok(!record.trouble);

  // The tab closed before the text was sent. It goes out when the tab opens.
  const before = typed.length;
  store.select(v, "b");
  mounted = false;
  pass(60_000);
  assert.equal(typed.length, before);
  mounted = true;
  control = { value: "" };
  store.join(v);
  pass(500);
  assert.equal(JSON.parse(control.value).id, "b");

  // A component without its control is a real failure, until the control returns.
  control = null;
  store.select(v, "a");
  pass(9000);
  assert.ok(!record.trouble);
  pass(2000);
  assert.equal(record.trouble, true);
  control = { value: "" };
  store.join(v);
  pass(500);
  assert.equal(record.trouble, false);
  assert.equal(JSON.parse(control.value).id, "a");
});

test("a write ends only when Marimo passed the text on, even from a replaced control", t => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
  const { Committed, Store, Writer } = setup();
  const pass = ms => { for (let i = 0; i < ms; i += 50) t.mock.timers.tick(50); };
  // The control shows what was typed, as a browser does, but Marimo may ignore it.
  const typed = [];
  let control = { value: "" }, takes = false;
  const writer = new Writer({
    find: () => control,
    type: (input, value) => { typed.push([input, value]); input.value = value; return takes; },
    changed: () => committed.publish(),
  });
  const committed = new Committed({ write: (r, message) => writer.write(r, message), share() {} });
  const store = new Store(committed), v = view(store, spec(1)), record = store.state(v);

  store.select(v, "a");
  pass(50);
  const [first, sent] = typed[0];
  assert.equal(first, control);
  // Showing the text is no proof, so the same control gets it again, changed only by a space.
  takes = true;
  pass(250);
  assert.deepEqual(typed.map(([, text]) => text), [sent, sent + " "]);
  assert.deepEqual(JSON.parse(control.value), JSON.parse(sent));
  pass(1000);
  assert.equal(typed.length, 2);
  assert.ok(!record.trouble);

  // A control that Marimo is replacing refuses. Its replacement shows what Marimo
  // last passed on, and gets the text.
  takes = false;
  store.select(v, "b");
  pass(50);
  control = { value: sent + " " };
  takes = true;
  pass(250);
  assert.equal(typed.at(-1)[0], control);
  assert.equal(JSON.parse(control.value).id, "b");
  // A control that Python rendered with the text needs nothing.
  const count = typed.length;
  control = { value: control.value };
  writer.write(record, () => control.value);
  pass(500);
  assert.equal(typed.length, count);
  assert.ok(!record.trouble);
});

test("after quick changes the newest text goes to Python once more", t => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
  const { Committed, Store, Writer } = setup();
  const pass = ms => { for (let i = 0; i < ms; i += 50) t.mock.timers.tick(50); };
  const typed = [], control = { value: "" };
  const writer = new Writer({
    find: () => control,
    type: (input, value) => { typed.push(value); input.value = value; return true; },
    changed() {},
  });
  const committed = new Committed({ write: (r, message) => writer.write(r, message), share() {} });
  const store = new Store(committed), v = view(store, spec(1, ["a", "b", "c"]));

  // One change, then another long after it: nothing goes twice.
  store.select(v, "a");
  pass(3000);
  store.select(v, "b");
  pass(3000);
  assert.deepEqual(typed.map(text => JSON.parse(text).id), ["a", "b"]);
  // Two quick changes: Marimo may apply them in either order, so the newest goes again.
  store.select(v, "c");
  pass(100);
  store.select(v, "a");
  pass(500);
  assert.equal(typed.length, 4);
  pass(1000);
  assert.equal(typed.length, 5);
  assert.equal(typed[4], typed[3] + " ");
  pass(3000);
  assert.equal(typed.length, 5);
});

test("a hover is temporary and a set cursor stays", () => {
  const { store } = setup();
  const v = view(store, spec(1));
  store.move(10);
  store.hover(20);
  store.hover(null);
  assert.deepEqual(v.times.slice(-3), [10, 20, 10]);
});

test("a brush is a preview until it is applied", () => {
  const { store, written, within } = setup();
  const chart = view(store, undefined, { ranges: [{ name: "span", seq: 1 }] });
  store.brush([0, 60_000]);
  assert.equal(store.range("span"), null);
  assert.equal(written.length, 0);
  store.filter("span", store.preview);
  assert.equal(store.preview, null);
  assert.deepEqual(written, [{
    v: 1, name: "span", revision: 1, from: "1970-01-01T00:00:00.000Z", to: "1970-01-01T00:01:00.000Z",
  }]);
  view(store, undefined, { ranges: [{ name: "span", seq: 2 }] }); // the cell ran again
  assert.deepEqual([...store.range("span")], [0, 60_000]);
  assert.equal(written.length, 2);
  store.filter("span", null);
  assert.deepEqual([written[2].from, written[2].to], [null, null]);
  store.leave(chart);
  assert.deepEqual([0, 59_999, 60_000, null].map(t => within(t, [0, 60_000])), [true, true, false, false]);
  assert.equal(within(null, null), true);
});

test("a brush over the whole axis keeps the last record", () => {
  const { brushed, within } = setup();
  const times = [100, 150, 200], kept = (a, b) => times.filter(t => within(t, brushed(a, b, 200)));
  assert.deepEqual(kept(100, 200), times);
  assert.deepEqual(kept(200, 100), times);
  assert.deepEqual(kept(100, 150), [100]);
  assert.equal(brushed(200, 200, 200), null);
});

function shell() {
  const { Host } = setup();
  const sent = [], later = [];
  const parent = { postMessage: (m, origin) => sent.push({ ...JSON.parse(JSON.stringify(m)), target: origin }) };
  let ready = 0;
  const host = new Host({ origin: "http://app", ancestors: () => [parent], ready: () => ready++, retry: f => later.push(f) });
  const say = (data, extra = {}) => host.receive({ origin: "http://app", source: parent, data: { v: 1, ...data }, ...extra });
  return { host, sent, later, say, parent, ready: () => ready };
}

test("nothing is posted without a token", () => {
  const { host, sent, say, ready } = shell();
  host.declare("flare");
  host.share({ flare: "a" });
  host.join(undefined);
  say({ type: "ci.host.ready" });
  assert.deepEqual([sent.length, ready()], [0, 0]);
});

test("the shell must be an ancestor at the application's origin", () => {
  const { host, sent, later, say, ready } = shell();
  host.declare("flare");
  host.join("t");
  assert.deepEqual(sent, [{ v: 1, type: "ci.host.hello", token: "t", names: ["flare"], target: "http://app" }]);
  later.shift()(); // the shell was not listening yet
  assert.equal(sent.length, 2);
  host.share({ flare: "a" });
  host.share({ flare: "b", "flare.v": "1" });
  assert.equal(sent.length, 2);
  say({ type: "ci.host.ready" }, { source: {} });
  say({ type: "ci.host.ready" }, { origin: "null" });
  say({ type: "ci.host.ready", v: 2 });
  assert.equal(ready(), 0);
  say({ type: "ci.host.ready" });
  assert.equal(ready(), 1);
  assert.deepEqual({ ...sent.at(-1).values }, { flare: "b", "flare.v": "1" });
  assert.equal(sent.at(-1).token, "t");
});

test("a time request accepts one answer to its own request", () => {
  const { host, sent, say } = shell();
  host.join("t");
  say({ type: "ci.host.ready" });
  const answers = [];
  host.useRange([0, 1000], (...answer) => answers.push(answer));
  const { request, from, to } = sent.at(-1);
  assert.deepEqual([from, to], ["1970-01-01T00:00:00.000Z", "1970-01-01T00:00:01.000Z"]);
  say({ type: "ci.time.result", request: "other", accepted: true });
  say({ type: "ci.time.result", request, accepted: false, reason: "empty interval" });
  say({ type: "ci.time.result", request, accepted: true });
  assert.deepEqual(answers, [[false, "empty interval"]]);
});

test("a line breaks at missing values and long gaps", () => {
  const { segments } = setup();
  const points = [[0, 1], [10, 2], [20, null], [30, 3], [40, 4], [61, 5]];
  const runs = tolerance => segments(points, tolerance).map(run => run.map(p => p[0]));
  assert.equal(JSON.stringify(runs()), "[[0,10],[30,40,61]]");
  assert.equal(JSON.stringify(runs(10)), "[[0,10],[30,40],[61]]");
});

test("the nearest sample must have a value and be within the tolerance", () => {
  const { nearest } = setup();
  const points = [[0, 1], [10, null], [20, 3]];
  assert.equal(nearest(points, 9, 5), null);
  assert.equal(nearest(points, 12, 9)[0], 20);
  assert.equal(nearest(points, 10, 10)[0], 0);
  assert.equal(nearest(points, 25, 5)[0], 20);
  assert.equal(nearest([], 0, 5), null);
});

test("a chart with several lines reads each one at the cursor", () => {
  const { reading } = setup();
  const t = Date.UTC(2026, 11, 10, 5), later = t + 60_000;
  const one = [{ label: "A", sample: [t, 1.5] }];
  assert.equal(reading(one, "V", "5 min"), "1.5 V at 10 Dec 05:00");
  const both = [...one, { label: "B", sample: [t, 2] }];
  assert.equal(reading(both, "V", "5 min"), "A 1.5 V · B 2 V at 10 Dec 05:00");
  const apart = [...one, { label: "B", sample: [later, 2] }, { label: "C", sample: null }];
  assert.equal(reading(apart, "", "5 min"), "A 1.5 at 10 Dec 05:00 · B 2 at 10 Dec 05:01 · C —");
  assert.equal(reading([{ label: "A", sample: null }], "V", "5 min"), "No sample within 5 min");
});

test("records at one time get separate markers", () => {
  const { stack } = setup();
  const levels = stack([["a", 0, 5], ["b", 0, 5], ["c", 1, 9], ["d", 9, 40]], 10, 3).map(m => [m[0], m[3]]);
  assert.equal(JSON.stringify(levels), '[["a",0],["b",1],["c",2],["d",0]]');
});

test("markers without room for another level form piles", () => {
  const { stack } = setup();
  const piles = (xs, levels) => JSON.stringify(stack(xs.map(x => [x, 0, x]), 10, levels).map(m => [m[3], m[4]]));
  assert.equal(piles([5, 5, 5, 5], 3), "[[0,-1],[1,-1],[2,0],[2,0]]");
  // Neighbors join one pile while each covers the next.
  assert.equal(piles([5, 11, 17, 40], 1), "[[0,0],[0,0],[0,0],[0,1]]");
});

test("axes use round steps and UTC labels", () => {
  const { timeTicks, valueTicks, short } = setup();
  const start = Date.parse("2026-12-10T20:00Z"), words = (to, count) => timeTicks(start, start + to, count).map(t => t[1]);
  assert.deepEqual([...words(8 * 3600e3, 5)], ["20:00", "22:00", "11 Dec", "02:00", "04:00"]);
  assert.deepEqual([...words(30e3, 4)], ["20:00:00", "20:00:10", "20:00:20", "20:00:30"]);
  assert.deepEqual([...valueTicks(0.05, 0.42, 4)], [0.1, 0.2, 0.3, 0.4]);
  assert.deepEqual([short(0.1 + 0.2), short(1234567)], ["0.3", "1234567"]);
});

test("a table counts its rows with thousands separators", () => {
  const { tableCount } = setup();
  assert.equal(tableCount({ first: 0, size: 50, total: 1260, all: 4246, filtered: true }),
    "1,260 of 4,246 in the filtered range · 1 to 50 of 1,260");
  assert.equal(tableCount({ first: 1200, size: 100, total: 1260, all: 1260, filtered: false }), "1,201 to 1,260 of 1,260");
  assert.equal(tableCount({ first: 0, size: 100, total: 12, all: 12, filtered: false }), "");
  assert.equal(tableCount({ first: 0, size: 100, total: 0, all: 12, filtered: true }), "0 of 12 in the filtered range · No rows");
});

test("tables and details show numbers as given", () => {
  const { text } = setup();
  assert.deepEqual([149597870.7, 149597875.7, -5e-9, 1234567, null].map(text),
    ["149597870.7", "149597875.7", "-5e-9", "1234567", "—"]);
});
