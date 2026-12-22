// Committed notebook choices, local workspace cursors, Marimo writes and host protocol.
// This module does not read the DOM; adapters supply transport and control access.
function workspaceState() {
  const patience = 10_000;
  const overlap = 1000; // posts closer than this can reach Python in any order
  const isText = (v) => typeof v === "string";

  // Committed values, shared by every workspace because Python has one control each.
  class Committed {
    constructor({ write, share }) {
      this.selections = new Map();
      this.ranges = new Map();
      this.stores = new Set();
      this.write = write;
      this.share = share;
    }
    declare(spec) {
      const old = this.selections.get(spec.name);
      if (old && spec.seq <= old.seq) return; // the same or an older declaration
      const next = {
        name: spec.name, version: spec.version, scope: spec.scope, seq: spec.seq,
        ids: new Set(spec.ids), id: spec.requested, status: spec.status,
        revision: 0, choice: {},
      };
      this.selections.set(spec.name, next);
      // After a new time range Python dropped a choice that the address still holds.
      if (!old && spec.dropped) this.shareSelection(next);
      if (old) {
        const keep = old.status === "selected" && old.version === next.version && next.ids.has(old.id);
        next.revision = old.revision + 1;
        if (keep) next.choice = old.choice;
        next.id = keep ? old.id : null;
        next.status = keep ? "selected" : "empty";
        clearTimeout(old.timer);
        // Python starts a new control from the link, not from the current choice.
        if (next.id !== spec.requested || next.status !== spec.status) this.write(next, selectionText);
        if (next.id !== old.id) this.shareSelection(next);
      }
      this.publish();
    }
    declareRange(spec) {
      const old = this.ranges.get(spec.name);
      if (old && spec.seq <= old.seq) return;
      const next = { name: spec.name, seq: spec.seq, revision: 0, range: null };
      this.ranges.set(spec.name, next);
      if (old) {
        clearTimeout(old.timer);
        Object.assign(next, { range: old.range, revision: old.revision + 1 });
        if (next.range) this.write(next, rangeText);
      }
      this.publish();
    }
    select(name, seq, id) {
      const s = this.selections.get(name);
      if (!s || seq !== s.seq || (id !== null && !s.ids.has(id))) return false;
      const status = id === null ? "empty" : "selected";
      if (id === s.id && status === s.status) return false;
      Object.assign(s, { id, status, revision: s.revision + 1, choice: {} });
      this.publish();
      this.write(s, selectionText);
      this.shareSelection(s);
      return true;
    }
    filter(name, range) {
      const r = this.ranges.get(name);
      if (!r || String(range) === String(r.range)) return;
      r.range = range;
      r.revision++;
      this.publish();
      this.write(r, rangeText);
    }
    // A write waits while no component holds its control. This one may hold it.
    resume(view) {
      for (const s of [view.spec, ...(view.ranges ?? [])])
        for (const record of [this.selections.get(s?.name), this.ranges.get(s?.name)])
          if (record?.unread && !record.timer && record.seq === s.seq) this.write(record, record.unread);
    }
    shareSelection(s) {
      this.share({ [s.name]: s.id, [`${s.name}.v`]: s.id === null ? null : s.version || null });
    }
    publish() {
      for (const store of this.stores) store.publish();
    }
  }

  const selectionText = (s) =>
    JSON.stringify({ v: 1, name: s.name, scope: s.scope, revision: s.revision, id: s.id });
  const rangeText = ({ name, revision, range }) => {
    const [from, to] = range ? range.map((t) => new Date(t).toISOString()) : [null, null];
    return JSON.stringify({ v: 1, name, revision, from, to });
  };

  // Marimo owns the hidden text control. Type into it as a person would. Marimo can
  // rebuild the control while this runs, and then ignores what was typed, so a write
  // ends only when Marimo has passed the text on.
  class Writer {
    // `find` gives the control, null while it is missing from a component on the
    // page, or undefined when no component holds it. `type` says whether Marimo took
    // the text.
    constructor({ find, type, changed }) {
      Object.assign(this, { find, type, changed });
      this.refused = new WeakSet();
    }
    write(record, message) {
      clearTimeout(record.timer);
      record.unread = message;
      const value = message(record), started = Date.now();
      const look = () => {
        record.timer = null;
        const input = this.find(record);
        // A tab that closed took the control along. Committed.resume continues later.
        if (input === undefined) return;
        if (input && this.send(input, value)) {
          record.unread = null;
          // Marimo can apply posts that overlap in the wrong order, or merge them into
          // the older one. After quick changes the newest goes once more, later.
          const quick = Date.now() - record.sentAt < overlap;
          record.sentAt = Date.now();
          if (quick) record.timer = setTimeout(() => this.again(record, value), overlap);
          return this.settle(record, false);
        }
        if (Date.now() - started > patience) return this.settle(record, true);
        record.timer = setTimeout(look, input ? 250 : 50);
      };
      record.timer = setTimeout(look);
    }
    again(record, value) {
      record.timer = null;
      const input = this.find(record);
      if (input) this.type(input, input.value === value ? value + " " : value);
    }
    send(input, value) {
      // Python rendered this text, or Marimo copied it from a control that took it.
      if (input.value === value && !this.refused.has(input)) return true;
      // Typing the text it shows changes nothing, so try again with a space. JSON ignores it.
      if (this.type(input, input.value === value ? value + " " : value)) return true;
      this.refused.add(input);
      return false;
    }
    settle(record, trouble) {
      if (Boolean(record.trouble) === trouble) return;
      record.trouble = trouble;
      this.changed();
    }
  }

  // One per workspace. Views join it and show what it tells them.
  class Store {
    constructor(committed) {
      this.committed = committed;
      this.views = new Set();
      this.cursor = this.hovered = this.preview = null;
      this.pointed = new Map(); // the choice of each selection that moved the cursor
    }
    join(view) {
      this.views.add(view);
      this.committed.stores.add(this);
      if (view.spec) this.declare(view.spec);
      for (const range of view.ranges ?? []) this.committed.declareRange(range);
      this.committed.resume(view);
      this.tell(view);
    }
    leave(view) {
      this.views.delete(view);
      if (this.hoverOwner === view) this.hover(null, view);
      if (!this.views.size) this.committed.stores.delete(this);
    }
    declare(spec) {
      this.committed.declare(spec);
    }
    state(view) {
      return this.committed.selections.get(view.spec?.name ?? view.answers);
    }
    range(name) {
      return this.committed.ranges.get(name)?.range ?? null;
    }
    select(view, id) {
      return this.committed.select(view.spec.name, view.spec.seq, id);
    }
    filter(name, range) {
      this.preview = null;
      this.committed.filter(name, range);
      this.publish();
    }
    brush(range) {
      this.preview = range;
      this.publish();
    }
    // A set cursor stays. A pointer shows another time only while it hovers.
    move(time) {
      this.cursor = time;
      this.tick();
    }
    // Selecting a record moves this workspace's cursor to it once. A workspace that
    // opens later still follows the current choice.
    point(selection, time) {
      if (this.pointed.get(selection.name) === selection.choice) return;
      this.pointed.set(selection.name, selection.choice);
      this.move(time);
    }
    hover(time, owner = null) {
      if (time === null && owner !== null && this.hoverOwner !== owner) return;
      this.hoverOwner = time === null ? null : owner;
      this.hovered = time;
      this.tick();
    }
    tick() {
      for (const view of this.views) view.time?.(this.hovered ?? this.cursor);
    }
    publish() {
      for (const view of this.views) this.tell(view);
    }
    tell(view) {
      view.show?.(this.state(view));
      view.time?.(this.hovered ?? this.cursor);
    }
  }

  // Every message carries the token from the frame address. Without one there is
  // no shell, as in the editor, and nothing is ever posted.
  class Host {
    constructor({ origin, ancestors, ready, retry }) {
      Object.assign(this, { origin, ancestors, onready: ready, retry });
      this.names = new Set();
      this.requests = new Map();
      this.pending = null;
      this.tries = 0;
    }
    join(token) {
      if (!token || this.token) return;
      this.token = token;
      this.hello();
    }
    declare(name) {
      if (this.names.has(name)) return;
      this.names.add(name);
      if (this.token) this.hello();
    }
    hello() {
      for (const w of this.ancestors())
        this.post(w, "ci.host.hello", { names: [...this.names] });
      // The shell can finish loading after the notebook.
      if (this.window || this.waiting || this.tries++ >= 20) return;
      this.waiting = true;
      this.retry(() => {
        this.waiting = false;
        if (!this.window) this.hello();
      });
    }
    post(target, type, fields) {
      target.postMessage({ v: 1, type, token: this.token, ...fields }, this.origin);
    }
    receive(e) {
      if (!this.token || e.origin !== this.origin || e.data?.v !== 1) return;
      if (!this.ancestors().includes(e.source)) return;
      if (e.data.type === "ci.host.ready" && !this.window) {
        this.window = e.source;
        if (this.pending) this.post(this.window, "ci.share", { values: this.pending });
        this.pending = null;
        this.onready();
      } else if (e.data.type === "ci.time.result" && e.source === this.window) {
        const answer = this.requests.get(e.data.request);
        this.requests.delete(e.data.request);
        answer?.(e.data.accepted === true, isText(e.data.reason) ? e.data.reason : "");
      }
    }
    share(values) {
      if (this.window) this.post(this.window, "ci.share", { values });
      else if (this.token) this.pending = { ...this.pending, ...values };
    }
    useRange([from, to], answer) {
      const request = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
      this.requests.set(request, answer);
      const [a, b] = [from, to].map((t) => new Date(t).toISOString());
      this.post(this.window, "ci.time.request", { request, from: a, to: b });
    }
    open(view, values) {
      this.post(this.window, "ci.view.open", { view, values });
    }
  }

  // The end is exclusive; a brush reaching the last sample ends just after it.
  function brushed(a, b, last) {
    const [from, to] = a < b ? [a, b] : [b, a];
    return from === to ? null : [from, to === last ? to + 1 : to];
  }
  const within = (t, range) => !range || (t !== null && t >= range[0] && t < range[1]);
  return { Committed, Writer, Store, Host, isText, brushed, within };
}
