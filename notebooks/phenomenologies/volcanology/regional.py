"""Great-circle cuts and notice coverage for the selected volcano."""

from html import escape

import marimo as mo


def overview(region):
    site = region.site
    elevation = site.get("elevation_m")
    summit = (
        f"Summit {elevation:,} m" if elevation is not None else "Elevation unavailable"
    )
    notices = (
        f"<strong>{len(region.reports):,} notices</strong> in the covered interval."
        if region.coverage
        else "No notice coverage in this interval."
    )
    return mo.Html(
        f"<h2>{escape(site['name'])}</h2><p>{escape(site['region'])} · "
        f"{escape(site['observatory'])} · {summit}</p>"
        f"<p>Within {region.radius} km: <strong>{len(region.thermal):,} thermal detections</strong> "
        f"and <strong>{len(region.earthquakes):,} earthquakes</strong>.</p>"
        f"<p>{notices} "
        "A notice count is not an eruption count.</p>"
    )


def bulletin(reports):
    if reports.empty:
        return mo.md(
            "No notices are available for this volcano in the selected interval. This does not establish that the volcano was inactive."
        )
    items = "".join(
        '<article style="padding:20px 0;border-bottom:1px solid #ffffff18">'
        f"<p>{row.time:%d %b %Y %H:%M} UTC · {escape(row.type)}</p>"
        f'<h3><a href="{escape(row.url, quote=True)}" target="_blank" rel="noopener noreferrer">{escape(row.title)}</a></h3>'
        f"<p>{escape(row.summary)}</p><p>{escape(row.alert.capitalize())} · Aviation color {escape(row.color.capitalize())}"
        f" · {escape(row.scope)} scope</p></article>"
        for row in reports.sort_values("time", ascending=False).itertuples()
    )
    return mo.Html(f'<section aria-label="USGS volcano notices">{items}</section>')
