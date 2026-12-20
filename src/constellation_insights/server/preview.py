"""Read-only page preview, independent of the weekly application."""

from html import escape

from starlette.applications import Starlette
from starlette.responses import HTMLResponse
from starlette.routing import Route

from ..science.page import project


def build_preview(*, fixtures=False, root=None):
    app = project(root, fixtures=fixtures)
    pages = app.pages

    def navigation(window):
        links = []
        for key, spec in pages.items():
            query = (
                f"?window={window}"
                if window in (spec.windows or (spec.window,))
                else ""
            )
            links.append(f'<a href="/p/{key}/{query}">{escape(spec.title)}</a>')
        return " ".join(links)

    documents = {}
    for key, spec in pages.items():
        windows = spec.windows or (spec.window,)
        for window in windows:
            controls = " ".join(
                f'<a href="?window={w}">{w}</a>'
                if w != window
                else f'<strong aria-current="true">{w}</strong>'
                for w in windows
            )
            page = app.page(key, window=window)
            documents[key, window] = controls + page.show()._repr_html_()

    def render(request):
        key = request.path_params.get("key")
        window = None
        body = "<h1>Phenomenologies</h1>"
        if key is not None:
            if key not in pages:
                return HTMLResponse("Unknown page", status_code=404)
            window = request.query_params.get("window", pages[key].window)
            if (key, window) not in documents:
                return HTMLResponse("Unsupported window", status_code=400)
            body = documents[key, window]
        return HTMLResponse(f"""<!doctype html><html lang="en"><meta charset="utf-8">
        <meta name="viewport" content="width=device-width,initial-scale=1">
        <title>Constellation Insights</title>
        <style>body{{margin:4vh auto;padding:0 4%;max-width:860px;background:#06070a;color:white;font:16px system-ui}}
        nav + main > strong, a{{display:inline-block;color:#e2c28d;padding:12px 14px 12px 0}}nav{{border-bottom:1px solid #344254}}</style>
        <nav><a href="/">Constellation Insights</a>{navigation(window)}</nav><main>{body}</main></html>""")

    return Starlette(routes=[Route("/", render), Route("/p/{key}/", render)])
