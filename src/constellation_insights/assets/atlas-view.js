// Connect one notebook Earth view to the application in this tab, and to the
// selections of the workspace around it. A Studio view has an opaque origin, so
// messages are the only channel it shares with either. Needs host.js.

// One opening from Overview sets the place and time. A view that has used it
// continues from where the reader left it: after a rerun, a refresh or Back.
function earthStart(saved, start, focus = null) {
  // A new authored subject, such as one selected storm, has its own fitted extent
  // and replay clock. A later rerun of that same subject keeps the reader's camera.
  if ((saved?.focus ?? null) !== focus)
    return { restore: null, seed: start?.id ?? saved?.seed ?? null };
  if (start?.id && saved?.seed !== start.id) return { begin: start, seed: start.id };
  return { restore: saved ?? null, seed: saved?.seed ?? null };
}

function focusEarthRecord(view, row) {
  if (!view || !Number.isFinite(row?.lat) || !Number.isFinite(row?.lon)) return;
  const zoom = view.camera?.().zoom;
  view.focusPlace(row.lat, row.lon, Math.max(6, Number.isFinite(zoom) ? zoom : 0));
}

// The windows above this one, nearest first.
function earthAncestors() {
  const found = [];
  for (let w = window; w !== w.parent && found.length < 8; w = w.parent) found.push(w.parent);
  return found;
}

function connectEarthView({ id, token }) {
  const origin = new URL(document.baseURI).origin;
  const storageKey = "ci.atlas.view." + id;
  const local = () => {
    try {
      return { saved: JSON.parse(sessionStorage.getItem(storageKey)), start: null };
    } catch {
      return { saved: null, start: null }; // an opaque origin has no storage
    }
  };
  // Without a token there is no application, as in the editor.
  let host = null;
  const opened = !token ? Promise.resolve(local()) : new Promise(done => {
    const timer = setTimeout(() => finish(null), 800);
    function finish(answer) {
      clearTimeout(timer);
      removeEventListener("message", hear);
      done(answer ?? local());
    }
    function hear({ data, source, origin: sender }) {
      if (sender !== origin || !earthAncestors().includes(source)) return;
      if (data?.v !== 1 || data.type !== "ci.atlas.state" || data.view !== id) return;
      host = source;
      finish({ saved: earthState(data.saved), start: earthHandoff(data.start) });
    }
    addEventListener("message", hear);
    for (const w of earthAncestors()) w.postMessage({ v: 1, type: "ci.atlas.open", token, view: id }, origin);
  });

  // A rerun removes this frame and a reload unloads the shell, both without waiting, so
  // a change is sent at once and only continuous motion waits for the next 150 ms.
  let timer = null, next = null, last = "", sent = -Infinity;
  function flush() {
    clearTimeout(timer);
    timer = null;
    if (!next) return;
    // Very many layers can outgrow the limit. The camera and time matter more.
    const state = earthState(next) ?? earthState({ ...next, visible: undefined });
    const text = JSON.stringify(state);
    if (state && text !== last) {
      last = text;
      sent = performance.now();
      if (host) host.postMessage({ v: 1, type: "ci.atlas.save", token, view: id, state }, origin);
      else try { sessionStorage.setItem(storageKey, text); } catch { /* opaque origin */ }
    }
    next = null;
  }
  addEventListener("pagehide", flush);

  // Linked charts show the view's time: at most ten a second, and always the last one.
  let time = null, moved = -Infinity, waiting = null;
  function tell() {
    waiting = null;
    moved = performance.now();
    for (const { port } of links.values()) port.postMessage({ type: "cursor", time });
  }

  // Each linking wrapper around this view sends one port per selection, again for every
  // hello, so a newer port replaces the one for the same selection and layer.
  const links = new Map(), listeners = [];
  const seen = new Map(); // the record each link last showed, kept across ports
  addEventListener("message", ({ data, source, ports }) => {
    if (source !== parent || parent === window || data?.v !== 1) return;
    if (data.type === "ci.view.ready") hello();
    if (data.type !== "ci.view.connect" || !ports?.[0]) return;
    if (typeof data.name !== "string" || typeof data.layer !== "string") return;
    const key = data.name + "\n" + data.layer;
    links.get(key)?.port.close();
    const link = { name: data.name, layer: data.layer, focus: data.focus === true, port: ports[0], state: null };
    links.set(key, link);
    if (time !== null) link.port.postMessage({ type: "cursor", time });
    link.port.onmessage = ({ data: message }) => {
      if (message?.type !== "state" || links.get(key) !== link) return;
      link.state = message;
      const id = message.status === "selected" ? message.id : null;
      // The first state that this page shows was chosen before it loaded.
      const fresh = seen.has(key) && seen.get(key) !== id;
      seen.set(key, id);
      for (const listener of listeners) listener(link, fresh);
    };
  });
  function hello() {
    if (parent !== window) parent.postMessage({ v: 1, type: "ci.view.hello" }, "*");
  }
  hello();

  return {
    opened,
    save(state) {
      next = state;
      const wait = sent + 150 - performance.now();
      if (wait <= 0) flush();
      else timer ??= setTimeout(flush, wait);
    },
    // A pan or zoom has come to rest.
    settle: flush,
    // A choice goes to every selection linked to its layer. Python decides.
    select(layer, key) {
      let linked = false;
      for (const { layer: name, state, port } of links.values()) {
        if (name !== layer || !state) continue;
        linked = true;
        const chosen = state.status === "selected" && state.id === key;
        port.postMessage({ type: "select", scope: state.scope, id: chosen ? null : key });
      }
      return linked;
    },
    cursor(value) {
      if (value === time) return;
      time = value;
      const wait = moved + 100 - performance.now();
      if (wait <= 0) tell();
      else waiting ??= setTimeout(tell, wait);
    },
    // Records that the selections hold, by layer.
    marks() {
      const marks = new Map();
      for (const { layer, state } of links.values())
        if (state?.status === "selected") marks.set(layer, new Set([...(marks.get(layer) ?? []), state.id]));
      return marks;
    },
    // The workspace can answer before the view is drawn. Its states still count.
    onState(listener) {
      listeners.push(listener);
      for (const link of links.values()) if (link.state) listener(link, false);
    },
  };
}
