const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

function application(pathname = "/p/overview/") {
  const entries = ["fleet", "aurora"].map(page => ({
    textContent: page === "fleet" ? "Satellite fleet" : "Aurora",
    dataset: {
      page, src: `/notebooks/${page}/?ci_window=6h`,
      toolbarIcon: page === "fleet" ? "satellite" : undefined,
    },
    // Relative links inside an inert template have no resolved pathname.
    getAttribute: () => `/p/${page}/?window=6h`,
  }));
  const home = "/p/overview/?window=6h";
  const template = {
    dataset: { home, title: "Research", window: "6h" },
    content: {
      querySelector: () => ({ outerHTML: "<div>Window</div>" }),
      querySelectorAll: () => entries,
    },
  };
  const location = new URL(pathname + "?window=6h", "http://localhost");
  const events = {};
  const listen = (name, handler) => { events[name] = handler; };
  const content = { replaceChildren(child) { this.firstChild = child; } };
  const element = () => ({
    classList: { toggle() {} }, setAttribute() {},
    getAttribute(name) { return this[name]; },
  });
  const dock = { ...element(), querySelector: selector => selector === ".ci-content" ? content : element() };
  const context = vm.createContext({
    initial: { studies: { fire: {title:"Fire"} } },
    location, URL, window: { addEventListener: listen },
    root: { addEventListener: listen },
    history: { pushState(_, __, url) { location.href = url; } },
    document: {
      getElementById: () => template,
      querySelectorAll: () => [],
      createElement: name => name === "aside" ? dock : element(),
    },
    $: selector => selector === "#workspace" ? {append() {}} :
      selector === "#ci-expand" ? element() : null,
    btn: () => "", icon: name => name, esc: String,
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../src/constellation_insights/assets/notebooks.js"), "utf8"), context);
  const app = context.initial.application;
  app.mount();
  function click(href, metaKey = false) {
    const target = { closest: () => ({ href: new URL(href, location).href }) };
    events.click({ target, metaKey, button: 0, preventDefault() {} });
  }
  return { app, dock, content, location, events, click, home };
}

test("the globe directory and shortcuts use only manifest routes", () => {
  const { app, dock, content } = application();
  assert.equal(dock.hidden, true);
  assert.equal(content.firstChild, undefined);
  assert.deepEqual(Object.keys(app.pages), ["fleet", "aurora"]);
  assert.match(app.shortcuts(), /href="\/p\/fleet\/\?window=6h".*Satellite fleet/);
  assert.doesNotMatch(app.shortcuts(), /Aurora/);
  assert.equal(app.link("fire", "Open fire", "study-link"), "");
  assert.equal(app.link("fire", "Fire"), "Fire");
  assert.match(app.link("", "Home"), /href="\/p\/overview\/\?window=6h"/);
});

test("deep links, tab-local navigation and Back replace only the active frame", () => {
  const { app, dock, content, location, events, click, home } = application("/p/aurora/");
  const first = content.firstChild;
  assert.equal(first.src, "/notebooks/aurora/?ci_window=6h");
  click(app.pages.aurora.url);
  click(app.pages.fleet.url, true);
  assert.equal(content.firstChild, first);
  click(app.pages.fleet.url);
  assert.equal(location.pathname, "/p/fleet/");
  assert.equal(content.firstChild.src, "/notebooks/fleet/?ci_window=6h");
  location.pathname = "/p/aurora/";
  events.popstate();
  assert.equal(content.firstChild.title, "Aurora");
  click(home);
  assert.equal(dock.hidden, true);
  assert.equal(content.firstChild, undefined);
});
