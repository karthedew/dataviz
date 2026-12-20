// Only the composed application supplies this directory. The science catalog
// still describes every layer, even when its notebook isn't in the menu.
function notebookApplication(template, studies) {
  const { home, title, window: timeWindow } = template.dataset;
  const controls = template.content.querySelector("#ci-controls").outerHTML;
  const entries = [...template.content.querySelectorAll("nav a")];
  const routes = new Map(entries.map(a => [
    new URL(a.getAttribute("href"), location.origin).pathname, a.dataset.page,
  ]));
  const pages = Object.fromEntries(entries.map(a => {
    const key = a.dataset.page;
    const study = studies[key];
    return [key, {
      title: a.textContent, url: a.getAttribute("href"), src: a.dataset.src,
      icon: a.dataset.toolbarIcon || study?.icon || "file-text",
      color: study?.color || "#e2c28d", category: study?.category || "Notebooks",
    }];
  }));

  function link(key, text, cls = "") {
    if (key && !Object.hasOwn(pages, key)) return cls ? "" : text;
    const url = key ? pages[key].url : home;
    return `<a class="${cls}" href="${esc(url)}" data-page="${esc(key)}">${text}</a>`;
  }

  function shortcuts() {
    return entries.filter(a => a.dataset.toolbarIcon).map(a => link(
      a.dataset.page, icon(a.dataset.toolbarIcon, 16) + "<span>" + esc(a.textContent) + "</span>", "open-lab",
    )).join("");
  }

  function mount() {
    const dock = document.createElement("aside");
    dock.id = "ci-notebook";
    dock.setAttribute("aria-label", "Notebook");
    dock.hidden = true;
    dock.innerHTML = `<div class="ci-heading">
        <strong></strong>
        ${btn("ci-expand", "Expand notebook", "maximize-2")}
        ${link("", icon("x"), "ci-close")}
      </div><div class="ci-content"></div>`;
    $("#workspace").append(dock);
    const close = dock.querySelector(".ci-close");
    close.title = "Close notebook";
    close.setAttribute("aria-label", close.title);
    const expand = $("#ci-expand");
    function resize(full) {
      dock.classList.toggle("ci-expanded", full);
      expand.title = full ? "Show globe beside notebook" : "Expand notebook";
      expand.setAttribute("aria-label", expand.title);
      expand.innerHTML = icon(full ? "panel-right-open" : "maximize-2");
    }
    expand.onclick = () => resize(!dock.classList.contains("ci-expanded"));

    const cards = document.querySelectorAll("#notebook-nav a[data-page]");
    const content = dock.querySelector(".ci-content");
    function navigate() {
      const key = routes.get(location.pathname);
      const page = key && pages[key];
      document.title = title + " · " + (page?.title || "Constellation view");
      for (const card of cards) {
        const current = card.dataset.page === key;
        card.classList.toggle("active", current);
        if (current) card.setAttribute("aria-current", "page");
        else card.removeAttribute("aria-current");
      }
      dock.hidden = !page;
      if (!page) {
        content.replaceChildren();
        resize(false);
        return;
      }
      if (content.firstChild?.getAttribute("src") === page.src) return;
      dock.querySelector("strong").textContent = page.title;
      const frame = document.createElement("iframe");
      frame.title = page.title;
      frame.src = page.src;
      content.replaceChildren(frame);
    }
    // A normal link still supports a new tab or a cold start. Within one tab
    // replace only the Marimo session, preserving the map, camera and replay.
    root.addEventListener("click", event => {
      const anchor = event.target.closest("a[data-page]");
      if (!anchor || event.defaultPrevented || event.button !== 0 ||
          event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      $("dialog[open]")?.close();
      if (location.href !== anchor.href) history.pushState(null, "", anchor.href);
      navigate();
    });
    window.addEventListener("popstate", navigate);
    navigate();
  }
  return { title, pages, timeWindow, controls, link, shortcuts, mount };
}

initial.application = notebookApplication(document.getElementById("ci-application"), initial.studies);
