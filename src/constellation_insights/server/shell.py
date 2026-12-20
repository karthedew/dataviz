"""Compose a notebook directory and controls without an HTTP request or server."""

from html import escape
from pathlib import Path

from ..application import Application, Notebook, State
from .controls import control_panel

ASSETS = Path(__file__).resolve().parents[1] / "assets"
STYLE = Path(__file__).with_name("application.css").read_text(encoding="utf-8")
NOTEBOOK_HEAD = """<style>
body, #App, #App .marimo-cell {
  background:#06070a!important;color:#f3f2ef;color-scheme:dark;
  --background:#15151b;--foreground:#f3f2ef;--input:#43434c;
  --secondary:#15151b;--secondary-foreground:#bdbdc6;
  --muted:#24252d;--muted-foreground:#bdbdc6;--border:#34343d;
  --popover:#131318;--popover-foreground:#f3f2ef;
  --primary:#e2c28d;--primary-foreground:#101016;
}
</style>"""


def _time_dialog(controls, selection):
    picker_css = (ASSETS / "time-picker.css").read_text(encoding="utf-8")
    picker_js = (ASSETS / "time-picker.js").read_text(encoding="utf-8")
    return f"""<button id="open-time" aria-haspopup="dialog">Time range · {escape(selection)}</button>
    <dialog class="week-info" aria-label="Time range">
    <form method="dialog"><button aria-label="Close">×</button></form>
    {controls}</dialog><style>{picker_css}</style>
    <script>{picker_js}
    document.querySelector("#open-time").onclick = () => {{
        const dialog = document.querySelector("dialog");
        dialog.showModal();
        bindTimeControl(dialog.querySelector(".ci-time-picker"));
    }};
    </script>"""


def render_shell(app: Application, active: Notebook | None, state: State) -> str:
    """A missing active notebook means the globe occupies the entire workspace."""
    query = escape(state.query())
    notebook_query = escape(state.query(notebook=True))
    controls, interval = control_panel(app, state)
    menu = []
    for page in app.pages:
        current = ' aria-current="page"' if page == active else ""
        shortcut = (
            f' data-toolbar-icon="{page.toolbar_icon}"' if page.toolbar_icon else ""
        )
        menu.append(
            f'<a href="/p/{page.id}/{query}" data-page="{page.id}"{shortcut} '
            f'data-src="/notebooks/{page.id}/{notebook_query}"{current}>{escape(page.title)}</a>'
        )
    title = escape(app.title)
    window = dict(state.values).get("window", "")
    if app.shell == "atlas":
        from .atlas import render_atlas

        directory = (
            f'<template id="ci-application" data-title="{title}" '
            f'data-home="/p/{app.home_id}/{query}" data-window="{escape(window)}">'
            f'<nav>{"".join(menu)}</nav><div id="ci-controls">{controls}</div></template>'
        )
        return render_atlas(directory, interval)

    active = active or app.pages[0]
    label = escape(active.title)
    if interval:
        controls = _time_dialog(controls, window or "Custom")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>{label} · {title}</title><style>{STYLE}</style></head>
    <body><header><a class="brand" href="/{query}"><span aria-hidden="true">✧</span>{title}</a>
    <nav aria-label="Notebooks">{"".join(menu)}</nav>{controls}</header>
    <iframe title="{label}" src="/notebooks/{active.id}/{notebook_query}"></iframe></body></html>"""
