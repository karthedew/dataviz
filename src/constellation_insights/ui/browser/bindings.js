// Adapters for native Marimo tables, asynchronous Python answers, Atlas ports and URL choices.
function workspaceBindings({ Component, host, esc, isText, onPick }) {
  // A native table publishes through its own value, which Python sends back.
  class Link extends Component {
    draw() {
      if (!this.$("slot:not([name])")) {
        this.content("<slot></slot>");
        // A rebuilt table starts empty. That is not a person clearing the selection.
        const note = () => {
          this.base = this.store?.state(this)?.revision;
          this.table = this.identity();
        };
        for (const type of ["pointerdown", "keydown"]) this.addEventListener(type, note, true);
      }
      this.answer = this.table !== undefined && this.table === this.identity() && this.published !== this.view.id;
      this.published = this.view.id;
    }
    identity() {
      return this.querySelector("marimo-ui-element")?.getAttribute("random-id");
    }
    show(s) {
      super.show(s);
      if (!this.answer) return;
      this.answer = false;
      // Someone chose another record since this click. The newer choice stays.
      if (s.revision === this.base && this.store.select(this, this.view.id)) this.base = s.revision;
    }
  }

  // A scientist's own HTML or SVG. Elements with data-ci-id select and show a record.
  class Marks extends Component {
    connectedCallback() {
      super.connectedCallback();
      if (!this.store) return;
      // Marimo can replace the chart while this element stays.
      this.observer = new MutationObserver(() => this.store && this.show(this.store.state(this)));
      this.observer.observe(this, { childList: true, subtree: true });
    }
    disconnectedCallback() {
      this.observer?.disconnect();
      super.disconnectedCallback();
    }
    draw() {
      if (this.$("slot:not([name])")) return;
      this.content('<slot></slot><p class="note unavailable" hidden></p>');
      onPick(this, "[data-ci-id]", (_, mark) => this.pick(mark.dataset.ciId));
    }
    show(s) {
      super.show(s);
      const id = s?.status === "selected" ? s.id : null;
      for (const mark of this.querySelectorAll("[data-ci-id]")) {
        if (!mark.hasAttribute("tabindex")) mark.setAttribute("tabindex", "0");
        if (!mark.hasAttribute("role")) mark.setAttribute("role", "button");
        mark.setAttribute("aria-pressed", String(mark.dataset.ciId === id));
      }
      const missing = s ? this.missing(s) : "";
      this.$(".unavailable").textContent = missing;
      this.$(".unavailable").hidden = !missing;
    }
  }

  // Python answers some time after a selection. Never show an answer for another one.
  class Result extends Component {
    draw() {
      this.answers = this.view.name;
      if (!this.$(".answer"))
        this.content('<p class="busy note" role="status">Updating</p><div class="answer"><slot></slot></div>');
    }
    show(s) {
      const { seq, id } = this.view;
      this.ariaBusy = String(Boolean(s) && (seq !== s.seq || id !== (s.status === "selected" ? s.id : null)));
    }
  }

  // A separate document, such as an Earth view, gets one private port per selection.
  // Its window identifies it, because a sandboxed frame has no origin.
  class Frame extends Component {
    connectedCallback() {
      super.connectedCallback();
      if (!this.store || this.hear) return;
      this.hear = (e) => {
        const frame = this.querySelector("iframe")?.contentWindow;
        if (frame && e.source === frame && e.data?.v === 1 && e.data.type === "ci.view.hello") this.connect(frame);
      };
      addEventListener("message", this.hear);
      // Either document can load first, so ask as well as listen.
      this.querySelector("iframe")?.contentWindow?.postMessage({ v: 1, type: "ci.view.ready" }, "*");
    }
    disconnectedCallback() {
      super.disconnectedCallback();
      removeEventListener("message", this.hear);
      this.hear = null;
      this.port?.close();
      this.port = null;
    }
    draw() {
      if (!this.$("slot:not([name])")) this.content("<slot></slot>");
    }
    connect(frame) {
      this.port?.close();
      const { port1, port2 } = new MessageChannel();
      this.port = port1;
      port1.onmessage = ({ data }) => this.store && this.port === port1 && this.receive(data);
      const { name } = this.spec, { layer, focus } = this.view;
      frame.postMessage({ v: 1, type: "ci.view.connect", name, layer, ...(focus ? { focus: true } : {}) }, "*", [port2]);
      this.show(this.store.state(this));
    }
    receive(message) {
      if (message?.type === "cursor" && Number.isFinite(message.time)) this.store.move(message.time);
      if (message?.type !== "select") return;
      const { scope, id } = message, s = this.store.state(this);
      const valid = scope === s.scope && (id === null || isText(id));
      if (valid) this.store.select(this, id);
      this.port.postMessage({ type: "result", accepted: valid && this.store.state(this).id === id });
    }
    show(s) {
      super.show(s);
      const { name, scope, revision, id, status } = s;
      this.port?.postMessage({ type: "state", name, layer: this.view.layer, scope, revision, id, status });
    }
  }

  // Values that the page address should carry. Only a change is worth sending,
  // because the address already explains the first one.
  const shared = new Map();
  const replaced = new Set();
  class Share extends Component {
    draw() {
      const { values, outdated, carried } = this.view, changed = {};
      for (const [name, [value, version]] of Object.entries(values)) {
        const now = JSON.stringify([value, version]);
        host.declare(name);
        // A value and its version always travel together. After a new time range
        // the address still holds the version of the old one.
        const renew = carried && !shared.has(name) && outdated.includes(name);
        if (renew || (shared.has(name) && shared.get(name) !== now)) {
          Object.assign(changed, { [name]: value, [`${name}.v`]: version });
          replaced.add(name);
        }
        shared.set(name, now);
      }
      if (Object.keys(changed).length) host.share(changed);
      this.content(outdated.some((name) => !replaced.has(name))
        ? '<p class="note" role="status">The model or data has changed since this link was made.</p>' : "");
    }
  }

  class Open extends Component {
    draw() {
      this.content(`<button>${esc(this.view.label)}</button>`);
      const pairs = Object.entries(this.view.values).map(([name, [value, version]]) => [[name, value], [`${name}.v`, version]]);
      this.$("button").onclick = () => host.open(this.view.view, Object.fromEntries(pairs.flat()));
    }
    show() {
      this.hidden = !host.window;
    }
  }
  return { link: Link, marks: Marks, result: Result, frame: Frame, share: Share, open: Open };
}
