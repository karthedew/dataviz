// Only served dashboards follow Icechunk. Never discard an interactive session.
function watchDashboard(model, page, document, interval = 60000) {
  let busy = false;
  let interacted = false;
  let offered = false;
  const interact = () => { interacted = true; };
  for (const name of ["pointerdown", "keydown", "wheel", "input"])
    page.addEventListener(name, interact, { capture: true, passive: true, once: true });

  async function check() {
    document.querySelector("#week-status")?.refresh?.();
    if (busy || offered || document.hidden) return;
    busy = true;
    try {
      const response = await page.fetch(model.snapshotUrl, { cache: "no-store" });
      if (!response.ok) return;
      const { snapshot } = await response.json();
      if (!snapshot || snapshot === model.snapshot || document.hidden) return;
      if (!interacted && !model.application?.active?.() && !document.querySelector('dialog[open], #play[title^="Pause"]')) {
        page.location.reload();
        return;
      }
      const button = document.createElement("button");
      button.id = "latest-snapshot";
      button.textContent = "Load new data";
      button.title = "Reload the dashboard with the latest published snapshot";
      button.onclick = () => page.location.reload();
      document.querySelector("header .actions").prepend(button);
      offered = true;
    } catch {
      // Connectivity loss leaves the current dashboard usable. Retry next tick.
    } finally {
      busy = false;
    }
  }
  page.setInterval(check, interval);
  document.addEventListener("visibilitychange", check);
  page.addEventListener("pageshow", (e) => { if (e.persisted) check(); });
}

watchDashboard(initial, window, document,
  typeof pollSeconds === "function" ? pollSeconds(window.location.search) * 1000 : 60000);
