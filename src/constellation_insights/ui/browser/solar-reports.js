// Adapt the existing pure science renderers to one component's shadow root.
// The caller supplies its query function, so two reports cannot share controls.
function solarReportRenderers($) {
  const esc = (text) => String(text).replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");
  const number = new Intl.NumberFormat("en-US", { maximumFractionDigits: 3 }).format;
  const dayLabel = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", timeZone: "UTC" }).format;
  function dateLabel(ms, mode) {
    const date = new Date(ms), time = date.toISOString().slice(11, 16);
    return mode === "date" ? dayLabel(date) : mode === "time" ? time : dayLabel(date) + " · " + time;
  }
  const solarDate = (iso, short = false) => iso ? dateLabel(Date.parse(iso), short ? "date" : undefined) : "—";
  const icon = () => '<svg aria-hidden="true" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="M7 17 17 7M7 7h10v10"/></svg>';
  /* solar-renderers */
  return { forecastWeek, planetaryKp, solarPlots, mountSolarWind };
}
