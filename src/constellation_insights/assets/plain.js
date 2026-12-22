// The shell without a globe. Its links load pages, so it only has to fill the frame.
function plainShell({ src, title }) {
  const $ = selector => document.querySelector(selector);
  // A frame in the markup would return from the browser's history with an old token.
  const frame = document.createElement("iframe");
  frame.title = title;
  frame.src = src + (takeCarried(location.pathname, location.search) ? "&_ci_carried=1" : "");
  $("main").append(frame);

  const picker = $(".ci-time-picker");
  if (picker) $("#open-time").onclick = () => {
    $("dialog").showModal();
    bindTimeControl(picker);
  };
  listenHost({
    frame: () => frame,
    token: new URLSearchParams(src.split("?")[1]).get("_ci_host"),
    calendar: picker && JSON.parse(picker.dataset.calendar),
    openView(view, search) {
      const link = [...document.querySelectorAll(".views a")].find(a => a.dataset.view === view);
      if (link) location.assign(withShared(link.getAttribute("href"), search));
    },
    refresh: () => carryShared(document, location.search),
  });
}
