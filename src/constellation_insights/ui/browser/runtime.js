// Mount the notebook once, bind Marimo controls and own custom-element lifecycles.
// Domain modules receive this interface, never another component's DOM.
function workspaceRuntime(state, style) {
  const { Committed, Writer, Store, Host, isText, within, brushed } = state;
  const { esc, text, count } = workspaceRuntime.format;
  const unreachable = "This selection can't reach Python. Reload the notebook.";
  const committed = new Committed({
    write: (record, message) => writer.write(record, message),
    share: (values) => host.share(values),
  });
  const writer = new Writer({
    find: findInput,
    // Marimo announces each value it sends to Python at once, with the control's object ID.
    type(input, value) {
      const id = input.getRootNode().host?.closest("marimo-ui-element")?.getAttribute("object-id");
      let took = false;
      const heard = (e) => { took ||= e.detail?.objectId === id; };
      document.addEventListener("marimo-value-ready", heard);
      try {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, value);
        input.dispatchEvent(new Event("input", { bubbles: true, composed: true }));
      } finally {
        document.removeEventListener("marimo-value-ready", heard);
      }
      return took && Boolean(id);
    },
    changed: () => committed.publish(),
  });
  const host = new Host({
    origin: new URL(document.baseURI).origin, // a sandboxed view has no origin of its own
    ancestors() {
      const found = [];
      for (let w = window; w !== w.parent && found.length < 8; ) found.push((w = w.parent));
      return found;
    },
    ready: () => committed.publish(),
    retry: (again) => setTimeout(again, 500),
  });
  addEventListener("message", (e) => host.receive(e));

  function findInput({ name, seq }) {
    let found;
    for (const store of committed.stores)
      for (const view of store.views) {
        const current = [view.spec, ...(view.ranges ?? [])].some((s) => s?.name === name && s.seq === seq);
        if (!current) continue;
        found = view.querySelector(`:scope > [slot=bind][data-name="${name}"] marimo-text`)
          ?.shadowRoot?.querySelector("input") ?? null;
        if (found) return found;
      }
    return found;
  }

  const stores = new WeakMap();
  function storeFor(element) {
    // A layout inside another one, or inside tabs, joins the outermost workspace.
    let root = element;
    for (let n = element; n; n = n.parentNode ?? n.host) if (n.classList?.contains("ci-workspace")) root = n;
    host.join(root.dataset.host);
    element.classList.toggle("alone", !root.classList.contains("ci-workspace"));
    if (!stores.has(root)) stores.set(root, new Store(committed));
    return stores.get(root);
  }
  // Marimo's tabs and accordions keep an unused copy of their content beside the
  // one they show. A copy must not join.
  function isCopy(element) {
    for (let p = element.parentElement; p; p = p.parentElement)
      if (p.localName.startsWith("marimo-") && p.shadowRoot) return true;
    return false;
  }

  const sheet = new CSSStyleSheet();
  sheet.replaceSync(style);

  class Component extends HTMLElement {
    static observedAttributes = ["data-view", "data-selection"];
    connectedCallback() {
      if (isCopy(this)) return;
      if (!this.shadowRoot) {
        this.attachShadow({ mode: "open" }).adoptedStyleSheets = [sheet];
        this.shadowRoot.innerHTML = `<div class="content"></div>
          <p class="trouble" role="alert" hidden>${unreachable}</p><slot name="bind" hidden></slot>`;
      }
      this.store = storeFor(this);
      this.update();
    }
    disconnectedCallback() {
      this.store?.leave(this);
      this.store = null;
    }
    attributeChangedCallback() {
      // Marimo sets the attributes one at a time.
      if (!this.store || this.queued) return;
      this.queued = true;
      queueMicrotask(() => {
        this.queued = false;
        if (this.store) this.update();
      });
    }
    update() {
      const { view, selection } = this.dataset;
      this.spec = selection ? JSON.parse(selection) : null;
      if (view !== this.drawn) {
        this.drawn = view;
        this.view = JSON.parse(view);
        this.ranges = [this.view.brush, this.view.filter].filter(Boolean);
        this.draw();
      }
      if (this.spec) host.declare(this.spec.name);
      this.store.join(this);
    }
    $(selector) {
      return this.shadowRoot.querySelector(selector);
    }
    content(html) {
      this.$(".content").innerHTML = html;
    }
    show(state) {
      const records = [state, ...(this.ranges ?? []).map((r) => committed.ranges.get(r.name))];
      this.$(".trouble").hidden = !records.some((r) => r?.trouble);
    }
    // Selecting the selected record again clears it.
    pick(id) {
      const s = this.store.state(this);
      this.store.select(this, s.status === "selected" && s.id === id ? null : id);
    }
    missing(s) {
      return s.status === "unavailable" ? `${s.name} ${s.id} isn't available in this data.` : "";
    }
  }
  // Enter selects what has focus, as a click does.
  function onPick(target, selector, pick) {
    const act = (e) => {
      const found = e.target.closest(selector);
      if (!found || (e.type === "keydown" && e.key !== "Enter")) return;
      e.preventDefault();
      pick(found.dataset.id, found);
    };
    target.addEventListener("click", act);
    target.addEventListener("keydown", act);
  }
  // Several records can share a position. Clicking there steps through them.
  function stepThrough(view, svg) {
    svg.addEventListener("click", (e) => {
      const mark = e.target.closest(".mark"), here = mark && view.places.get(mark.dataset.place);
      if (!here || here.length < 2) return;
      e.stopImmediatePropagation();
      const s = view.store.state(view), at = s.status === "selected" ? here.indexOf(s.id) : -1;
      view.store.select(view, here[at + 1] ?? null);
    }, true);
  }

  function press(view, s) {
    for (const mark of view.shadowRoot.querySelectorAll(".mark")) {
      const on = s?.status === "selected" && mark.dataset.id === s.id;
      if (mark.ariaPressed === String(on)) continue;
      mark.ariaPressed = String(on);
      // Draw the selection above its neighbors, unless moving it would drop the focus.
      if (on && view.shadowRoot.activeElement !== mark) mark.parentNode.append(mark);
    }
  }

  // Native Marimo inputs render in shadow roots. A study opts into their skin
  // without replacing their controls, values or keyboard behavior. Newly mounted
  // controls (including a tab opened later) receive the same stylesheet.
  class Theme extends HTMLElement {
    connectedCallback() {
      const study = this.closest(".ci-study");
      if (!study || isCopy(this)) return;
      this.roots = new Set();
      this.sheet = new CSSStyleSheet();
      this.sheet.replaceSync(this.querySelector("style")?.textContent ?? "");
      const apply = (element) => {
        if (!this.isConnected || element.closest(".ci-study") !== study) return;
        const root = element.shadowRoot;
        if (!root || this.roots.has(root)) return;
        root.adoptedStyleSheets = [...root.adoptedStyleSheets, this.sheet];
        this.roots.add(root);
      };
      const scan = () => {
        // Marimo replaces controls while the study stays mounted. Holding their
        // detached roots here would also retain the old controls and their data.
        for (const root of this.roots) if (!root.host.isConnected || root.host.closest(".ci-study") !== study) {
          root.adoptedStyleSheets = root.adoptedStyleSheets.filter(sheet => sheet !== this.sheet);
          this.roots.delete(root);
        }
        for (const element of study.querySelectorAll("marimo-dropdown, marimo-tabs")) {
          if (element.shadowRoot) apply(element);
          else customElements.whenDefined(element.localName).then(() => apply(element));
        }
      };
      this.observer = new MutationObserver(scan);
      this.observer.observe(study, { childList: true, subtree: true });
      scan();
    }
    disconnectedCallback() {
      this.observer?.disconnect();
      for (const root of this.roots ?? [])
        root.adoptedStyleSheets = root.adoptedStyleSheets.filter((sheet) => sheet !== this.sheet);
      this.roots?.clear();
    }
  }
  return { Component, host, esc, text, count, isText, within, brushed, onPick, stepThrough, press, tags: { theme: Theme } };
}
workspaceRuntime.format = (() => {
  const esc = (v) => String(v).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
  const text = (v) => (v == null ? "—" : String(v));
  const count = (n) => n.toLocaleString("en-US");
  return { esc, text, count };
})();
