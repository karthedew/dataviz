const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const asset = name => fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets", name), "utf8");
const home = "http://localhost";
const bounds = ["2026-12-09T04:00Z", "2026-12-16T04:00Z"];
const plain = value => JSON.parse(JSON.stringify(value));

function memory() {
  const items = new Map();
  return {
    items,
    getItem: key => items.get(key) ?? null,
    setItem: (key, value) => items.set(key, String(value)),
    removeItem: key => items.delete(key),
  };
}

function page({ search = "", calendar = { bounds, presets: {}, other: "", persist: false }, storage } = {}) {
  const top = {}, opened = [], replies = [];
  top.parent = top;
  const frame = { parent: top }, inner = { parent: frame }, other = { parent: top };
  for (const w of [frame, inner, other]) w.postMessage = (data, target) => replies.push([plain(data), target]);
  let receive, refreshed = 0;
  const location = { origin: home, pathname: "/p/study/", search, hash: "", assign: url => opened.push(["time", url]) };
  const context = vm.createContext({
    URLSearchParams, location,
    window: { addEventListener: (_, handler) => { receive = handler; } },
    history: { state: null, replaceState(_, __, url) { location.search = new URL(url, home).search; } },
    ...(storage && { sessionStorage: storage }),
  });
  for (const name of ["host.js", "time-picker.js"]) vm.runInContext(asset(name), context);
  const element = { contentWindow: frame };
  context.listenHost({
    frame: () => element, token: "t", calendar,
    openView: (view, query) => opened.push([view, query]), refresh: () => refreshed++,
  });
  const send = (data, { source = inner, origin = "null" } = {}) => receive({ data, source, origin });
  return {
    context, location, opened, replies, frame, inner, other, send, refreshed: () => refreshed,
    say: (type, fields) => send({ v: 1, token: "t", type, ...fields }),
  };
}

test("only the active frame with the token is heard", () => {
  const hello = { v: 1, token: "t", type: "ci.host.hello", names: ["flare"] };
  const p = page();
  p.send(hello, { source: p.other });
  p.send(hello, { origin: "https://example.org" });
  p.send({ ...hello, v: 2 });
  p.send({ ...hello, token: "wrong" });
  p.send({ ...hello, token: undefined });
  p.send({ ...hello, names: "flare" });
  p.send({ ...hello, type: "toString" });
  p.send(null);
  assert.deepEqual(p.replies, []);
  p.send(hello);
  p.send(hello, { source: p.frame, origin: home });
  // Only a sandboxed sender has no origin to address.
  assert.deepEqual(p.replies, [[{ v: 1, type: "ci.host.ready" }, "*"], [{ v: 1, type: "ci.host.ready" }, home]]);
});

test("a sender may be nested, but not endlessly", () => {
  const { context, frame } = page();
  const nest = depth => depth ? { parent: nest(depth - 1) } : frame;
  assert.equal(context.ownsFrame(frame, nest(7)), true);
  assert.equal(context.ownsFrame(frame, nest(8)), false);
});

test("a requested range is widened to minutes and kept within the calendar", () => {
  const { timeRequest } = page().context;
  const range = (from, to) => plain(timeRequest({ from, to }, bounds));
  assert.deepEqual(range("2026-12-11T10:01:30.5Z", "2026-12-11T16:01:01Z"), { from: "2026-12-11T10:01Z", to: "2026-12-11T16:02Z" });
  assert.deepEqual(range("2026-12-01T00:00Z", "2026-12-09T05:00:00+00:00"), { from: bounds[0], to: "2026-12-09T05:00Z" });
  for (const [from, to, reason] of [
    ["yesterday", bounds[1], "malformed"], [null, bounds[1], "malformed"], ["2026-13-41T00:00Z", bounds[1], "malformed"],
    ["2026-12-11T10:00", "2026-12-11T12:00", "not a UTC interval"],
    ["2026-12-11T10:00+02:00", "2026-12-11T12:00+02:00", "not a UTC interval"],
    ["2026-12-11T10:00Z", "2026-12-11T10:00Z", "empty interval"],
    ["2026-11-11T10:00Z", "2026-11-12T10:00Z", "outside the available dates"],
  ]) assert.deepEqual(range(from, to), { reason });
});

test("a time request is answered and then followed", () => {
  const p = page({ search: "?window=6h&sel.flare=f1" });
  p.say("ci.time.request", { request: "1", from: "2026-12-11T12:00Z", to: "2026-12-11T10:00Z" });
  assert.deepEqual(p.replies.pop()[0], { v: 1, type: "ci.time.result", request: "1", accepted: false, reason: "empty interval" });
  assert.deepEqual(p.opened, []);
  p.say("ci.time.request", { request: "2", from: "2026-12-11T10:00Z", to: "2026-12-11T12:00Z" });
  assert.deepEqual(p.replies.pop()[0], { v: 1, type: "ci.time.result", request: "2", accepted: true });
  assert.deepEqual(Object.fromEntries(new URLSearchParams(p.opened[0][1])), {
    from: "2026-12-11T10:00Z", to: "2026-12-11T12:00Z", "sel.flare": "f1",
  });
  const none = page({ calendar: null });
  none.say("ci.time.request", { request: "3", from: "2026-12-11T10:00Z", to: "2026-12-11T12:00Z" });
  assert.equal(none.replies[0][0].reason, "this application has no time range");
});

test("sharing changes declared names in the address and nothing else", () => {
  const p = page({ search: "?window=6h" });
  p.say("ci.share", { values: { flare: "f1", "flare.v": "r1" } });
  assert.equal(p.location.search, "?window=6h");
  p.say("ci.host.hello", { names: ["flare"] });
  p.say("ci.share", { values: { flare: "f1", "flare.v": "r1", storm: "s1" } });
  assert.equal(p.location.search, "?window=6h&sel.flare=f1&sel.flare.v=r1");
  p.say("ci.share", { values: { flare: "f1", "flare.v": "r1" } });
  assert.equal(p.refreshed(), 1);
  p.say("ci.share", { values: { flare: "x".repeat(201) } });
  p.say("ci.share", { values: { flare: 7 } });
  assert.equal(p.refreshed(), 1);
  // An old version never stays beside a new value.
  p.say("ci.share", { values: { flare: "f2", "flare.v": null } });
  assert.equal(p.location.search, "?window=6h&sel.flare=f2");
  p.say("ci.share", { values: { flare: null, "flare.v": null } });
  assert.equal(p.location.search, "?window=6h");
  assert.deepEqual(p.opened, []);
});

test("an address holds at most eight selections", () => {
  const { mergeShared, sharedPairs, withShared } = page().context;
  const names = [..."abcdefghij"];
  const merged = mergeShared("", Object.fromEntries(names.map(n => [n, "1"])), names);
  assert.equal(new URLSearchParams(merged).size, 8);
  assert.equal(new URLSearchParams(mergeShared(merged, { a: "2", j: "2" }, ["a", "j"])).get("sel.a"), "2");
  assert.equal(sharedPairs("?" + names.map(n => `sel.${n}=1&sel.${n}.v=r`).join("&")).length, 16);
  assert.equal(withShared("/p/x/?window=6h&sel.old=1", "?window=24h&sel.a=b%20c"), "/p/x/?window=6h&sel.a=b+c");
});

test("a shared name is as long as a declared one at most", () => {
  const p = page({ search: `?sel.${"a".repeat(201)}=1&sel.b=2` });
  const [fits, long] = ["a".repeat(200), "a".repeat(201)];
  p.say("ci.view.open", { view: "models", values: { [long]: "x" } });
  p.say("ci.view.open", { view: "models", values: { [long + ".v"]: "r" } });
  p.say("ci.host.hello", { names: [long] });
  p.say("ci.share", { values: { [long]: "x" } });
  assert.deepEqual(p.opened, []);
  assert.equal(p.refreshed(), 0);
  p.say("ci.view.open", { view: "models", values: { [fits]: "x" } });
  assert.equal(new URLSearchParams(p.opened.pop()[1]).get("sel." + fits), "x");
  // Nor does an address that already holds one carry it to another link.
  assert.deepEqual(plain(p.context.sharedPairs(p.location.search)), [["sel.b", "2"]]);
});

test("opening a view carries its values and Studio's own links keep the selection", () => {
  const p = page({ search: "?window=6h&sel.flare=f1&sel.storm=s1&sel.storm.v=r1" });
  p.say("ci.view.open", { view: "models", values: { model: "base", storm: null } });
  assert.deepEqual(p.opened.pop(), ["models", "?window=6h&sel.flare=f1&sel.model=base"]);
  p.say("ci.view.open", { view: 5, values: {} });
  const moved = { type: "marimo-studio:navigate-view", view: "models" };
  p.send(moved, { source: p.inner, origin: "null" });
  p.send(moved, { source: p.frame, origin: "https://example.org" });
  assert.deepEqual(p.opened, []);
  p.send(moved, { source: p.frame, origin: home });
  assert.deepEqual(p.opened.pop(), ["models", p.location.search]);
});

test("a new time range tells the next frame once that its selections are carried over", () => {
  const storage = memory();
  const p = page({ search: "?window=6h&sel.flare=f1&sel.flare.v=r1", storage });
  const { takeCarried, frameAddress } = p.context;
  p.say("ci.time.request", { request: "r", from: "2026-12-15T07:00Z", to: "2026-12-15T07:17Z" });
  const [, opened] = p.opened.pop();
  assert.equal(storage.items.size, 1);
  // The server may write the selections in another order.
  const reloaded = "?from=2026-12-15T07%3A00Z&to=2026-12-15T07%3A17Z&sel.flare.v=r1&sel.flare=f1";
  assert.equal(new URLSearchParams(opened).get("sel.flare"), "f1");
  assert.equal(takeCarried("/p/other/", reloaded, storage), false);
  assert.equal(storage.items.size, 0);
  p.say("ci.time.request", { request: "s", from: "2026-12-15T07:00Z", to: "2026-12-15T07:17Z" });
  assert.equal(takeCarried("/p/study/", reloaded, storage), true);
  assert.equal(takeCarried("/p/study/", reloaded, storage), false);
  // A link someone made, or another selection, is no carried page.
  p.say("ci.time.request", { request: "t", from: "2026-12-15T07:00Z", to: "2026-12-15T07:17Z" });
  assert.equal(takeCarried("/p/study/", "?window=6h&sel.flare=f2&sel.flare.v=r1", storage), false);
  // Without selections nothing is carried, and an older mark goes.
  storage.setItem("ci.carried.1", "{}");
  page({ search: "?window=6h", storage }).say("ci.time.request", { request: "u", from: "2026-12-15T07:00Z", to: "2026-12-15T07:17Z" });
  assert.equal(storage.items.size, 0);
  assert.equal(takeCarried("/p/study/", "?window=6h", null), false);
  assert.equal(frameAddress("/notebooks/x/?ci_window=6h", "t", true), "/notebooks/x/?ci_window=6h&_ci_host=t&_ci_carried=1");
  assert.equal(frameAddress("/notebooks/x/", "t", false), "/notebooks/x/?_ci_host=t");
});
