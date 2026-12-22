"""Compose a notebook directory and controls without an HTTP request or server."""

import json
import secrets
from html import escape
from pathlib import Path
from typing import TYPE_CHECKING

from ..config.application import Application, Notebook, State
from .controls import control_panel

if TYPE_CHECKING:
    from ..config.declare import Platform

ASSETS = Path(__file__).resolve().parents[1] / "assets"
STYLE = Path(__file__).with_name("application.css").read_text(encoding="utf-8")
SATELLITE = Path(__file__).with_name("satellite.css").read_text(encoding="utf-8")
NOTEBOOK_HEAD = """<style>
body, #App, #App .marimo-cell {
  background:#06070a!important;color:#f3f2ef;color-scheme:dark;
  --background:#15151b;--foreground:#f3f2ef;--input:#43434c;
  --secondary:#15151b;--secondary-foreground:#bdbdc6;
  --muted:#24252d;--muted-foreground:#bdbdc6;--border:#34343d;
  --popover:#131318;--popover-foreground:#f3f2ef;
  --primary:#e2c28d;--primary-foreground:#101016;
}
/* Marimo stays in its light theme here, so Markdown keeps dark prose colours. */
#App .prose {
  --tw-prose-body:#f3f2ef;--tw-prose-headings:#f3f2ef;--tw-prose-bold:#f3f2ef;
  --tw-prose-links:#f3f2ef;--tw-prose-quotes:#f3f2ef;--tw-prose-code:#f3f2ef;
  --tw-prose-kbd:#f3f2ef;--tw-prose-kbd-shadows:#ffffff1a;
  --tw-prose-lead:#bdbdc6;--tw-prose-counters:#bdbdc6;--tw-prose-captions:#bdbdc6;
  --tw-prose-bullets:#bdbdc6;--tw-prose-hr:#34343d;--tw-prose-quote-borders:#34343d;
  --tw-prose-th-borders:#43434c;--tw-prose-td-borders:#34343d;
  --tw-prose-pre-code:#f3f2ef;--tw-prose-pre-bg:#15151b;
}
</style>"""


def page_path(app, page, view=None):
    """The one address of a page, with the default view left out."""
    if page is None:
        return f"/p/{app.home_id}/"
    if not isinstance(page, Notebook):
        return f"/soh/{page.id}/"
    named = view and view != page.views.default
    return f"/p/{page.id}/{view}/" if named else f"/p/{page.id}/"


def _satellite_header(satellite):
    """What every State of Health page says above its notebook."""
    sensors = "".join(
        f'<abbr title="{escape(sensor.name)}">{escape(sensor.code)}</abbr>'
        for sensor in satellite.instruments
    )
    fields = {
        "Constellation": escape(satellite.group_name),
        "Agency": escape(satellite.agency),
        "NORAD ID": satellite.id,
        "Instruments": sensors or "None declared",
    }
    rows = "".join(
        f"<div><dt>{name}</dt><dd>{value}</dd></div>" for name, value in fields.items()
    )
    return (
        f'<header class="ci-satellite" data-satellite="{satellite.id}" '
        f'style="--satellite:{satellite.color or "#e2c28d"}">'
        f"<h1>{escape(satellite.name)}</h1><dl>{rows}</dl></header>"
    )


def _time_dialog(controls, selection):
    picker_css = (ASSETS / "time-picker.css").read_text(encoding="utf-8")
    return f"""<button id="open-time" aria-haspopup="dialog">Time range · {escape(selection)}</button>
    <dialog class="week-info" aria-label="Time range">
    <form method="dialog"><button aria-label="Close">×</button></form>
    {controls}</dialog><style>{picker_css}</style>"""


def _link(href, text, current, **data):
    """A link whose empty data attributes are left out."""
    attributes = "".join(
        f' data-{name}="{escape(value)}"' for name, value in data.items() if value
    )
    selected = ' aria-current="page"' if current else ""
    return f'<a href="{escape(href)}"{attributes}{selected}>{escape(text)}</a>'


def _menu(app, active, query, notebook_query):
    links = []
    for page in app.pages:
        names = page.views.names if page.views else ()
        links.append(
            _link(
                page_path(app, page) + query,
                page.title,
                page == active,
                page=page.id,
                **{"toolbar-icon": page.toolbar_icon},
                views=" ".join(names) if len(names) > 1 else "",
                src=f"/notebooks/{page.id}/{notebook_query}",
            )
        )
    return "".join(links)


def _satellites(app, active, query, notebook_query):
    """Satellites with a notebook. They have a page but no place in the menu."""
    members = [s for s in app.satellites.values() if app.satellites.notebook(s.id)]
    links = [
        _link(
            page_path(app, satellite) + query,
            satellite.name,
            satellite == active,
            page=f"soh/{satellite.id}",
            src=f"/notebooks/soh/{satellite.id}/{notebook_query}",
        )
        for satellite in members
    ]
    return "".join(links), "".join(map(_satellite_header, members))


def render_shell(
    app: Application,
    active: Notebook | Platform | None,
    state: State,
    view: str | None = None,
    selection=None,
) -> str:
    """A missing active notebook means the globe occupies the entire workspace."""
    query, notebook_query = state.query(), state.query(notebook=True)
    controls, interval = control_panel(app, state)
    if selection:
        notebook_query = selection.query(state, interval)
    menu = _menu(app, active, query, notebook_query)
    title = escape(app.title)
    window = dict(state.values).get("window", "")
    # Only the notebook in our frame learns this, so only it can send us messages.
    token = secrets.token_urlsafe(16)
    if app.shell == "atlas":
        from .atlas import render_atlas

        satellites, headers = _satellites(app, active, query, notebook_query)
        directory = (
            f"<style>{SATELLITE}</style>"
            f'<template id="ci-application" data-title="{title}" '
            f'data-home="/p/{app.home_id}/{escape(query)}" '
            f'data-window="{escape(window)}" data-token="{token}">'
            f'<nav data-menu="pages">{menu}</nav>'
            f'<nav data-menu="satellites">{satellites}</nav>'
            f'<div id="ci-headers">{headers}</div>'
            f'<div id="ci-controls">{controls}</div></template>'
        )
        return render_atlas(app, directory, interval, selection)
    return _plain(app, active or app.pages[0], state, view, menu, controls, token)


def _plain(app, active, state, view, menu, controls, token):
    """The shell without a globe. Every link loads a page."""
    title, query = escape(app.title), state.query()
    header = selector = ""
    if isinstance(active, Notebook):
        label, source = active.title, f"/notebooks/{active.id}/"
        if active.views and len(active.views.names) > 1:
            current = view or active.views.default
            links = "".join(
                _link(
                    page_path(app, active, name) + state.query(shared=True),
                    name.replace("-", " ").capitalize(),
                    name == current,
                    view=name,
                )
                for name in active.views.names
            )
            selector = f'<nav class="views" aria-label="Views">{links}</nav>'
    else:
        label, source = active.name, f"/notebooks/soh/{active.id}/"
        header = f"<style>{SATELLITE}</style>{_satellite_header(active)}"
    if view:
        source += f"{view}/"
    if any(choice.calendar for choice in app.choices):
        controls = _time_dialog(controls, dict(state.values).get("window", "Custom"))
    shared = state.query(notebook=True, shared=True)
    source += f"{shared}&_ci_host={token}" if shared else f"?_ci_host={token}"
    settings = json.dumps({"src": source, "title": label}).replace("<", r"\u003c")
    scripts = "".join(
        f"<script>{(ASSETS / name).read_text(encoding='utf-8')}</script>"
        for name in ("time-picker.js", "host.js", "plain.js")
    )
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>{escape(label)} · {title}</title><style>{STYLE}</style></head>
    <body><header class="toolbar"><a class="brand" href="/{escape(query)}"><span aria-hidden="true">✧</span>{title}</a>
    <nav aria-label="Notebooks">{menu}</nav>{selector}{controls}</header>
    <main>{header}</main>{scripts}<script>plainShell({settings});</script></body></html>"""
