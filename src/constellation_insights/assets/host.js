// Messages from the notebook in the page's frame, for both shells. A message counts only
// if it comes from inside that frame and repeats the token from the frame's address.

// The selections an address carries, within the server's limits: eight names, each with
// an optional data version.
function sharedPairs(search) {
  const params = new URLSearchParams(search), pairs = [];
  const fits = key => params.has(key) && isShareable(params.get(key));
  for (const key of new Set(params.keys())) {
    if (!key.startsWith("sel.") || !isName(key.slice(4)) || !fits(key)) continue;
    if (pairs.filter(([name]) => !name.endsWith(".v")).length === 8) break;
    for (const part of [key, key + ".v"]) if (fits(part)) pairs.push([part, params.get(part)]);
  }
  return pairs;
}

function isShareable(value) {
  return typeof value === "string" && value.length >= 1 && value.length <= 200;
}

// Every route a name takes into the address has the same limit, or a link could grow without end.
function isName(text) {
  return typeof text === "string" && /^[a-z][a-z0-9_]*$/.test(text) && text.length <= 200;
}

// The same link with the selections of `search` in place of its own.
function withShared(href, search) {
  const [path, own = ""] = href.split("?");
  const query = new URLSearchParams(own);
  for (const key of [...query.keys()]) if (key.startsWith("sel.")) query.delete(key);
  for (const [key, value] of sharedPairs(search)) query.append(key, value);
  return query.size ? path + "?" + query : path;
}

// Links that keep the page open must also keep what is selected on it now.
function carryShared(root, search) {
  for (const [selector, name] of [[".control a, .views a", "href"], [".control form", "action"]])
    for (const element of root.querySelectorAll(selector))
      element.setAttribute(name, withShared(element.getAttribute(name), search));
}

// A new time range loads the page again with the selections of the old range. A
// notebook may lack them now, which is no broken link, so the next frame is told so
// once. The mark stays in this tab and never enters an address.
const carriedKey = "ci.carried.1";
function storedTab() {
  try {
    return sessionStorage;
  } catch {
    return null;
  }
}
const carriedPairs = search => JSON.stringify(sharedPairs(search).sort());

function markCarried(pathname, search, storage = storedTab()) {
  try {
    const shared = carriedPairs(search);
    if (shared === "[]") storage?.removeItem(carriedKey);
    else storage?.setItem(carriedKey, JSON.stringify({ pathname, shared }));
  } catch { /* the selections then count as a link */ }
}

// Whether this page came from a new time range. Each page load reads the mark once.
function takeCarried(pathname, search, storage = storedTab()) {
  try {
    const mark = JSON.parse(storage?.getItem(carriedKey) ?? "null");
    storage?.removeItem(carriedKey);
    return mark?.pathname === pathname && mark.shared === carriedPairs(search);
  } catch {
    return false;
  }
}

// The frame address of a notebook. Comparisons of addresses leave these keys out.
function frameAddress(src, token, carried) {
  return src + (src.includes("?") ? "&" : "?") + "_ci_host=" + token + (carried ? "&_ci_carried=1" : "");
}

// Set or clear the named selections. A value and its version always travel together.
function mergeShared(search, values, names) {
  const query = new URLSearchParams(search);
  for (const name of names) {
    if (!Object.hasOwn(values, name)) continue;
    const key = "sel." + name, value = values[name];
    const version = value === null ? null : values[name + ".v"] ?? null;
    if (value !== null && !query.has(key) && sharedPairs(query).filter(([k]) => !k.endsWith(".v")).length === 8) continue;
    for (const [part, text] of [[key, value], [key + ".v", version]]) {
      if (text === null) query.delete(part);
      else query.set(part, text);
    }
  }
  return query.size ? "?" + query : "";
}

// An Earth view saves its camera, time and layers here, at most 8 KB of them.
const earthStateLimit = 8192;
function earthState(state) {
  if (!state || typeof state !== "object" || Array.isArray(state)) return null;
  try {
    return JSON.stringify(state).length < earthStateLimit ? state : null;
  } catch {
    return null;
  }
}

// Storage outlives the code that wrote it, so a saved Overview is used only in its
// proper form: a camera that restore() can place.
function earthOverview(state) {
  if (!earthState(state) || !["globe", "tiles"].includes(state.view)) return null;
  return Number.isFinite(state.lat) && Number.isFinite(state.lon) ? state : null;
}

// The place and time that Overview hands to one notebook, or null.
function earthHandoff(start) {
  if (!start || typeof start !== "object") return null;
  const { id, address, lat, lon, zoom, time } = start;
  const optional = value => value === null || Number.isFinite(value);
  if (typeof id !== "string" || !id || id.length > 64 || typeof address !== "string" || address.length > 200) return null;
  if (!Number.isFinite(lat) || !Number.isFinite(lon) || !optional(zoom) || !optional(time)) return null;
  return { id, address, lat, lon, zoom, time };
}

function isViewId(text) {
  return typeof text === "string" && /^[a-z][a-z0-9_-]{0,63}$/.test(text);
}

// The address of a page as the tab names it: lightning, lightning/models or soh/60133.
function earthPage(pathname) {
  return pathname.replace(/^\/(p\/)?/, "").replace(/\/$/, "");
}

// This tab's Earth views: the Overview, the place it handed to the notebook it opened,
// and each notebook view by "<page>[/<view>]/<id>". Other tabs and the server never see it.
function earthTab(storage) {
  const key = "ci.atlas.tab.1";
  let tab = { overview: null, handoff: null, views: {} };
  try {
    const { overview, handoff, views } = JSON.parse(storage.getItem(key)) ?? {};
    if (views && typeof views === "object" && !Array.isArray(views))
      tab = { overview: earthOverview(overview), handoff: earthHandoff(handoff), views };
  } catch { /* nothing saved, or no storage */ }
  return {
    read: () => tab,
    write(change) {
      tab = { ...tab, ...change };
      try {
        storage.setItem(key, JSON.stringify(tab));
      } catch { /* kept for this page only */ }
    },
  };
}

function sessionTab() {
  try {
    return earthTab(sessionStorage);
  } catch {
    return earthTab(null);
  }
}

// Studio nests its view, so the sender can be several frames down.
function ownsFrame(frame, source) {
  for (let w = source, level = 0; w && level < 8; w = w.parent, level++) {
    if (w === frame) return true;
    if (w === w.parent) return false;
  }
  return false;
}

// The names in a set of shared values, or null when a field has the wrong form.
function sharedNames(values) {
  if (!values || typeof values !== "object" || Array.isArray(values)) return null;
  const names = new Set();
  for (const [key, value] of Object.entries(values)) {
    const name = key.replace(/\.v$/, "");
    if (!isName(name) || !(value === null || isShareable(value))) return null;
    names.add(name);
  }
  return names.size <= 8 ? [...names] : null;
}

// The message if this page should act on it. Everything else is ignored silently.
function checkMessage({ data, source, origin }, { frame, token, home }) {
  if (data?.v !== 1 || !frame || !ownsFrame(frame, source)) return null;
  // A sandboxed Studio view has the origin "null".
  if ((origin !== home && origin !== "null") || !token || data.token !== token) return null;
  const valid = {
    "ci.host.hello": () => Array.isArray(data.names) && data.names.length <= 100 && data.names.every(isName),
    "ci.time.request": () => isShareable(data.request),
    "ci.share": () => sharedNames(data.values) !== null,
    "ci.view.open": () => isShareable(data.view) && sharedNames(data.values) !== null,
    "ci.atlas.open": () => isViewId(data.view),
    "ci.atlas.save": () => isViewId(data.view) && earthState(data.state) !== null,
  };
  return Object.hasOwn(valid, data.type) && valid[data.type]() ? data : null;
}

// A UTC range in whole minutes within the calendar, or the reason there is none.
function timeRequest({ from, to }, bounds) {
  const stamps = [from, to];
  const iso = t => typeof t === "string" && t.length <= 40 && /^\d{4}-\d\d-\d\dT\d\d:\d\d/.test(t) && !isNaN(Date.parse(t));
  if (!stamps.every(iso)) return { reason: "malformed" };
  if (!stamps.every(t => /(Z|[+-]00:00)$/.test(t))) return { reason: "not a UTC interval" };
  const [start, end] = stamps.map(Date.parse), minute = 60_000;
  if (start >= end) return { reason: "empty interval" };
  const a = Math.max(Math.floor(start / minute) * minute, Date.parse(bounds[0]));
  const b = Math.min(Math.ceil(end / minute) * minute, Date.parse(bounds[1]));
  if (a >= b) return { reason: "outside the available dates" };
  const stamp = t => new Date(t).toISOString().slice(0, 16) + "Z";
  return { from: stamp(a), to: stamp(b) };
}

// The shell says which frame is active, what its calendar allows, how it opens a view
// and which of its links follow a changed selection. Earth views keep their state in `tab`.
function listenHost({ frame, token, calendar, openView, refresh, tab = sessionTab() }) {
  let known = null, names = new Set();
  window.addEventListener("message", event => {
    const current = frame();
    if (!current) return;
    if (current !== known) {
      known = current;
      names = new Set();
    }
    // Studio's own page reports a link to a sibling view. It has no token.
    if (event.data?.type === "marimo-studio:navigate-view") {
      if (event.source === current.contentWindow && event.origin === location.origin)
        openView(event.data.view, location.search);
      return;
    }
    const message = checkMessage(event, { frame: current.contentWindow, token, home: location.origin });
    if (!message) return;
    const reply = fields => event.source.postMessage({ v: 1, ...fields }, event.origin === "null" ? "*" : event.origin);
    if (message.type === "ci.host.hello") {
      for (const name of message.names) if (names.size < 8) names.add(name);
      reply({ type: "ci.host.ready" });
    } else if (message.type === "ci.time.request") {
      const range = calendar ? timeRequest(message, calendar.bounds)
        : { reason: "this application has no time range" };
      const answer = { type: "ci.time.result", request: message.request, accepted: !range.reason };
      reply(range.reason ? { ...answer, reason: range.reason } : answer);
      if (!range.reason) openTimeRange(calendar, range);
    } else if (message.type === "ci.share") {
      const search = mergeShared(location.search, message.values, names);
      if (search === location.search) return;
      history.replaceState(history.state, "", location.pathname + search + location.hash);
      refresh();
    } else if (message.type === "ci.view.open") {
      openView(message.view, mergeShared(location.search, message.values, sharedNames(message.values)));
    } else if (message.type === "ci.atlas.open") {
      const page = earthPage(location.pathname), { views, handoff } = tab.read();
      reply({
        type: "ci.atlas.state", view: message.view, saved: earthState(views[page + "/" + message.view]),
        // Only the page that Overview opened starts from its place.
        start: handoff?.address === page ? handoff : null,
      });
    } else if (message.type === "ci.atlas.save") {
      const key = earthPage(location.pathname) + "/" + message.view;
      tab.write({ views: { ...tab.read().views, [key]: message.state } });
    }
  });
}
