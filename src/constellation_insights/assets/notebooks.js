// Only the composed application supplies this directory. The science catalog
// still describes every layer, even when its notebook isn't in the menu.
function notebookApplication(template, studies) {
  const { home, title, token, window: timeWindow } = template.dataset;
  const { content } = template;
  const controls = content.querySelector("#ci-controls");
  const calendar = content.querySelector(".ci-time-picker")?.dataset.calendar;
  const listed = menu => [...content.querySelectorAll(`nav[data-menu=${menu}] a`)].map(a => [a.dataset.page, {
    title: a.textContent, url: a.getAttribute("href"), src: a.dataset.src,
    views: a.dataset.views?.split(" ") ?? [], shortcut: a.dataset.toolbarIcon,
  }]);
  const pages = Object.fromEntries(listed("pages").map(([key, page]) => {
    const study = studies[key];
    return [key, {
      ...page,
      icon: page.shortcut || study?.icon || "file-text",
      color: study?.color || "#e2c28d", category: study?.category || "Notebooks",
    }];
  }));
  // Satellites have pages of their own but no place in the notebook menu.
  const satellites = Object.fromEntries(listed("satellites"));

  // The default view comes first and adds nothing to an address.
  const withView = (url, view) => view ? url.replace(/(?=\?|$)/, view + "/") : url;
  const routes = new Map();
  for (const [key, page] of Object.entries({ ...pages, ...satellites }))
    for (const view of ["", ...page.views.slice(1)])
      routes.set(new URL(withView(page.url, view), location.origin).pathname, { key, page, view });
  const overview = new URL(home, location.origin).pathname;
  const active = () => routes.get(location.pathname)?.page;

  function link(key, text, cls = "") {
    if (key && !Object.hasOwn(pages, key)) return cls ? "" : text;
    const url = key ? pages[key].url : home;
    return `<a class="${cls}" href="${esc(url)}" data-page="${esc(key)}">${text}</a>`;
  }

  function shortcuts() {
    return Object.entries(pages).filter(([, page]) => page.shortcut).map(([key, page]) => link(
      key, icon(page.shortcut, 16) + "<span>" + esc(page.title) + "</span>", "open-lab",
    )).join("");
  }

  const health = id => satellites["soh/" + id]?.url ?? "";

  // The globe engines are large, so a tab loads them when it first shows the Overview.
  const engines = typeof globeScripts === "undefined" ? [] : [...globeScripts];
  let loading;
  const load = () => loading ??= loadEngines();
  async function loadEngines() {
    while (engines.length) {
      const script = document.createElement("script");
      script.src = engines[0];
      const loaded = await new Promise(done => {
        script.onload = () => done(true);
        script.onerror = () => done(false);
        document.head.append(script);
      });
      if (loaded) engines.shift();
      else {
        script.remove();
        await retry("The globe could not load.");
      }
    }
  }
  function retry(problem) {
    const notice = document.createElement("div");
    notice.className = "ci-problem";
    notice.setAttribute("role", "alert");
    notice.innerHTML = `<p>${esc(problem)}</p><button>Try again</button>`;
    notice.hidden = !!active();
    document.body.append(notice);
    return new Promise(done => {
      notice.querySelector("button").onclick = () => {
        notice.remove();
        done();
      };
    });
  }

  // This tab's Earth views. They survive a reload and a calendar change.
  const tab = sessionTab();
  function mount(atlas) {
    const main = document.createElement("main");
    main.id = "ci-notebook";
    main.hidden = true;
    $("#workspace").after(main);
    const views = document.createElement("nav");
    views.className = "ci-views";
    views.setAttribute("aria-label", "Views");
    views.hidden = true;
    $("#menu").before(views);
    const resized = document.createComment("views");
    const cards = document.querySelectorAll("#notebook-nav a[data-page]");

    let frame = null;
    let shown = ""; // the address that the notebook in the frame now stands for
    let carried = takeCarried(location.pathname, location.search);
    let running = !active();
    // A satellite, place or time in the address wins over the view this tab saved.
    const linked = ["sat", "body", "lat", "t", "now"].some((key) => atlas?.query?.has(key));
    if (running && !linked) atlas?.restore?.(tab.read().overview);
    const remember = () => {
      if (running) tab.write({ overview: atlas?.capture?.() ?? tab.read().overview });
    };
    window.addEventListener("pagehide", remember);

    const address = ({ page, view }) => withShared(withView(page.src, view), location.search);
    function selector({ page, view }) {
      views.hidden = page.views.length < 2;
      views.innerHTML = page.views.map((name, i) => {
        const url = withShared(withView(page.url, i ? name : ""), location.search);
        const label = name[0].toUpperCase() + name.slice(1).replaceAll("-", " ");
        return `<a href="${esc(url)}" data-view="${esc(name)}"${name === (view || page.views[0]) ? ' aria-current="page"' : ""}>${esc(label)}</a>`;
      }).join("");
    }

    async function navigate() {
      // Only the first frame of this page load follows a new time range.
      const carry = carried;
      carried = false;
      const route = routes.get(location.pathname);
      const page = route?.page;
      const satellite = page && Object.hasOwn(satellites, route.key);
      document.title = title + " · " + (page?.title || "Constellation view") + (satellite ? " · State of Health" : "");
      for (const card of cards) {
        const current = card.dataset.page === route?.key;
        card.classList.toggle("active", current);
        if (current) card.setAttribute("aria-current", "page");
        else card.removeAttribute("aria-current");
      }
      // Save the Overview camera while its canvas still has a size.
      if (page) remember();
      root.classList.toggle("notebook-open", !!page);
      const notice = document.querySelector(".ci-problem");
      if (notice) notice.hidden = !!page;
      main.hidden = !page;
      if (page) selector(route);
      else views.hidden = true;
      // The toolbar measures itself again when its actions change.
      $(".actions").append(resized);
      if (!page) {
        frame = null;
        shown = "";
        main.replaceChildren();
        await load();
        if (active() || running) return;
        running = true;
        atlas?.resume?.(linked ? undefined : tab.read().overview);
        return;
      }
      if (running) atlas?.suspend?.();
      running = false;
      const src = address(route);
      if (shown === src) return;
      shown = src;
      frame = document.createElement("iframe");
      frame.title = page.title;
      frame.src = frameAddress(src, token, carry);
      const header = satellite && content.querySelector(`#ci-headers [data-satellite="${route.key.slice(4)}"]`);
      main.setAttribute("aria-label", page.title);
      main.replaceChildren(...(header ? [header.cloneNode(true)] : []), frame);
    }
    function open(url) {
      const target = new URL(url, location.href).href;
      if (location.href !== target) history.pushState(null, "", target);
      navigate();
    }
    // A normal link still supports a new tab or a cold start. Within one tab
    // replace only the Marimo session, preserving the map, camera and replay.
    root.addEventListener("click", event => {
      const anchor = event.target.closest("a[data-page], a[data-view]");
      if (!anchor || event.defaultPrevented || event.button !== 0 ||
          event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const { pathname } = new URL(anchor.href);
      if (!routes.has(pathname) && pathname !== overview) return;
      event.preventDefault();
      $("dialog[open]")?.close();
      // Each opening from Overview hands its place and time to that notebook, once.
      const place = running && routes.has(pathname) && atlas?.place?.();
      if (place) {
        const id = Date.now().toString(36) + Math.random().toString(36).slice(2);
        tab.write({ handoff: { id, address: earthPage(pathname), ...place } });
      }
      open(anchor.href);
    });
    window.addEventListener("popstate", navigate);
    listenHost({
      frame: () => frame,
      token,
      tab,
      calendar: calendar && JSON.parse(calendar),
      openView(view, search) {
        const { page } = routes.get(location.pathname) ?? {};
        const place = page ? page.views.indexOf(view) : -1;
        if (place >= 0) open(withShared(withView(page.url, place ? view : ""), search));
      },
      refresh() {
        const route = routes.get(location.pathname);
        selector(route);
        shown = address(route);
      },
    });
    navigate();
  }

  return {
    title, pages, timeWindow, link, shortcuts, mount, health, active, load,
    // The dialog shows these whenever it opens, on whichever page that is.
    get controls() {
      carryShared(controls, location.search);
      return controls.outerHTML;
    },
  };
}

initial.application = notebookApplication(document.getElementById("ci-application"), initial.studies);
