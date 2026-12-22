// Composition root for the installed notebook UI. Every bundle is scoped to this
// document; repeated Marimo outputs reuse the same registered elements and stores.
(() => {
  const page = globalThis;
  if (page.customElements?.get("ci-table")) return;
  const state = workspaceState();
  if (!page.customElements) {
    // Pure module interfaces are also useful without a browser.
    const base = { ...workspaceRuntime.format, Component: class {}, ...state };
    const { tags: chartTags, ...charts } = workspaceCharts(base);
    const { tableCount } = workspaceCatalogs(base);
    page.ciWorkspace = { ...state, ...workspaceRuntime.format, ...charts, tableCount };
    return;
  }
  const runtime = workspaceRuntime(state, workspaceStyle);
  const tags = {
    ...runtime.tags,
    ...workspaceCatalogs(runtime).tags,
    ...workspaceCharts(runtime).tags,
    ...workspaceBindings(runtime),
    ...workspaceSolar(runtime, {
      solarReplayWindow, createEventClock, solarPulseMs, solarRegionTracks,
      createSolarSurface, solarReplayFrame, solarReportRenderers, solarReportStyle,
    }),
  };
  for (const [name, element] of Object.entries(tags)) customElements.define(`ci-${name}`, element);
})();
