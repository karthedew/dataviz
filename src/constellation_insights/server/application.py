"""One application shell around independently reactive Marimo sessions."""

from urllib.parse import quote, unquote

import marimo
from starlette.applications import Starlette
from starlette.responses import HTMLResponse, RedirectResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from ..application import load_app
from .shell import ASSETS, NOTEBOOK_HEAD, render_shell


def build_app(path="constellation-insights.toml"):
    return mount_app(load_app(path))


def mount_app(app, *, start=None):
    pages = {p.id: p for p in app.pages}
    builder = marimo.create_asgi_app(html_head=NOTEBOOK_HEAD)
    for page in app.pages:
        builder = builder.with_app(
            path=f"/notebooks/{page.id}", root=str(page.notebook)
        )

    private = {"Cache-Control": "private, no-store"}
    remembered = {choice.key: choice for choice in app.choices if choice.persist}

    def current_state(request):
        preferences = {
            key: unquote(request.cookies.get(f"ci_pref_{key}", ""))
            for key in remembered
        }
        return app.state(request.query_params, preferences)

    async def remember(request):
        key = request.path_params["key"]
        field = request.path_params["field"]
        if (key not in pages and key != app.home_id) or field not in remembered:
            return HTMLResponse("Unknown preference", status_code=404)
        if request.headers.get("sec-fetch-site") == "cross-site" or not remembered[
            field
        ].supplied(request.query_params):
            return HTMLResponse("Invalid preference request", status_code=400)
        try:
            state = current_state(request)
        except ValueError as exc:
            return HTMLResponse(str(exc), status_code=400)
        response = RedirectResponse(
            f"/p/{key}/{state.query()}", status_code=303, headers=private
        )
        response.set_cookie(
            f"ci_pref_{field}",
            quote(state.preference(field), safe=""),
            max_age=30 * 24 * 3600,
            httponly=True,
            samesite="lax",
            secure=request.url.scheme == "https",
        )
        return response

    async def home(request):
        try:
            state = current_state(request)
        except ValueError as exc:
            return HTMLResponse(str(exc), status_code=400)
        return RedirectResponse(
            f"/p/{start or app.home_id}/{state.query()}", headers=private
        )

    def render(request):
        key = request.path_params["key"]
        if key not in pages and key != app.home_id:
            return HTMLResponse("Unknown notebook", status_code=404)
        try:
            state = current_state(request)
        except ValueError as exc:
            return HTMLResponse(str(exc), status_code=400)
        return HTMLResponse(render_shell(app, pages.get(key), state), headers=private)

    routes = [
        Route("/", home),
        Route("/p/{key}/", render),
        Route("/p/{key}/preferences/{field}/", remember, methods=["POST"]),
    ]
    if app.shell == "atlas":
        from .. import imagery

        routes.append(Mount("/assets", app=StaticFiles(directory=ASSETS)))
        routes.extend(imagery.routes())
    routes.append(Mount("/", app=builder.build()))
    return Starlette(routes=routes)
