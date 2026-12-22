"""One application shell around independently reactive Marimo sessions."""

import asyncio
import json
import logging
import re
import sys
from contextlib import AsyncExitStack, asynccontextmanager
from urllib.parse import quote, unquote

import marimo
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import (
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
)
from starlette.routing import Mount, Route

from ..config.application import load_app
from ..config.session import KEY, describe
from .assets import Assets, NotebookAssets, workspace_runtime
from .shell import ASSETS, NOTEBOOK_HEAD, page_path, render_shell


def build_app(path="constellation-insights.toml"):
    return mount_app(load_app(path))


class Hosted:
    """Tell each Marimo session which page and satellite its mount belongs to."""

    def __init__(self, app, describe):
        self.app, self.describe = app, describe

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            path = scope["path"].removeprefix(scope.get("root_path", ""))
            meta = {**(scope.get("meta") or {}), KEY: self.describe(path)}
            scope = {**scope, "meta": meta}
        await self.app(scope, receive, send)


class HideToken(logging.Filter):
    """Keep each frame's message token out of uvicorn's request and WebSocket lines."""

    def filter(self, record):
        if isinstance(record.args, tuple):
            record.args = tuple(
                re.sub(r"(_ci_host=)[^&\s]*", r"\1-", arg)
                if isinstance(arg, str)
                else arg
                for arg in record.args
            )
        return True


HIDE_TOKEN = HideToken()


class Public:
    """Browser files that a Studio view can load. Its sandbox has no origin."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def allow(message):
            if message["type"] == "http.response.start":
                headers = [*message["headers"], (b"access-control-allow-origin", b"*")]
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, allow)


class ViewLinks:
    """Let a link inside a sandboxed Studio view move the page around it.

    Studio answers some of these links by loading the other view's address inside its
    own sandbox, which the shell cannot see. Only such a request has no same-origin
    initiator, so it gets a page that asks the shell to open the view.
    """

    PAGE = """<!doctype html><title>Opening view</title><script>
top.postMessage({{v: 1, type: "ci.view.open", view: {view}, values: {{}},
  token: new URLSearchParams(location.search).get("_ci_host")}}, location.origin);
</script>"""

    def __init__(self, app, views):
        self.app, self.views = app, views

    async def __call__(self, scope, receive, send):
        app = self.app
        if scope["type"] == "http" and scope["method"] == "GET":
            path = scope["path"].removeprefix(scope.get("root_path", "")).strip("/")
            request = Request(scope)
            if (
                (path or self.views.default) in self.views.names
                and "_ci_host" in request.query_params
                and request.headers.get("sec-fetch-dest") == "iframe"
                and request.headers.get("sec-fetch-site") == "cross-site"
            ):
                page = self.PAGE.format(view=json.dumps(path or self.views.default))
                app = HTMLResponse(page, headers={"Cache-Control": "no-store"})
        await app(scope, receive, send)


def _mount_notebooks(app):
    """Studio applications and their views by mount path, and one for the rest."""

    def session(page, satellite=None):
        return {
            "assets": "/assets",
            "imagery": app.shell == "atlas",
            "shell": app.shell,
            "page": page,
            "satellite": satellite,
            "satellites": bool(app.satellites),
        }

    builder = marimo.create_asgi_app(html_head=NOTEBOOK_HEAD)
    studio, sessions, problems = {}, {}, []
    for page in app.pages:
        path = f"/notebooks/{page.id}"
        sessions[path + "/"] = session(page.id)
        if page.views is None:
            builder = builder.with_app(path=path, root=str(page.notebook))
            continue
        import marimo_studio
        from marimo_studio.errors import MarimoStudioError

        try:
            child = marimo_studio.create_asgi_app(page.notebook)
            studio[path] = child, page.views
        except MarimoStudioError as exc:
            problems.append(f"{page.notebook}: {exc}")
    if problems:
        raise ValueError("\n".join(problems))
    for id, satellite in app.satellites.items():
        if notebook := app.satellites.notebook(id):
            path = f"/notebooks/soh/{id}"
            sessions[path + "/"] = session(f"soh/{id}", describe(satellite))
            builder = builder.with_app(path=path, root=str(notebook))

    def describe_path(path):
        # Satellites that share a notebook share one Marimo application, so only the
        # address tells their sessions apart.
        owners = [prefix for prefix in sessions if path.startswith(prefix)]
        return sessions[max(owners, key=len)] if owners else session("")

    return studio, builder.build(), describe_path


def mount_app(app, *, start=None):
    # uvicorn's logging setup replaces handlers but keeps a logger's filters.
    for name in ("uvicorn.access", "uvicorn.error"):
        logging.getLogger(name).addFilter(HIDE_TOKEN)
    root = str(app.root)
    if root not in sys.path:
        sys.path.insert(0, root)  # Studies import their own modules by project path.
    studio, ordinary, describe_path = _mount_notebooks(app)

    def prepare():
        from .atlas import warm

        try:
            warm(app)
        except Exception:
            # The page that needs the Overview repeats the work and the error.
            logging.getLogger("uvicorn.error").exception("Overview not prepared")

    @asynccontextmanager
    async def lifespan(_):
        async with AsyncExitStack() as stack:
            # Starlette doesn't start the lifespan of a mounted application.
            for child, _ in studio.values():
                await stack.enter_async_context(child.router.lifespan_context(child))
            main = sys.modules["__main__"]
            warming = (
                asyncio.create_task(asyncio.to_thread(prepare))
                if app.shell == "atlas"
                else None
            )
            try:
                yield
            finally:
                if warming:
                    await warming
                # Open sessions keep their kernel threads, and so this process, alive.
                managers = {
                    id(manager): manager
                    for route in ordinary.routes
                    if isinstance(route, Mount)
                    and (manager := getattr(route.app.state, "session_manager", None))
                }
                for manager in managers.values():
                    await manager.shutdown()
                # A kernel replaces __main__. Studio refuses to stop while one that it
                # doesn't own is still there.
                sys.modules["__main__"] = main

    private = {"Cache-Control": "private, no-store"}
    pages = {page.id: page for page in app.pages}
    remembered = {choice.key: choice for choice in app.choices if choice.persist}

    live = None
    if app.shell == "atlas":
        from ..storage.mode import enabled
        from .atlas import Publications

        if enabled():
            live = Publications()

    class PublicationUnavailable(Exception):
        """Report a service outage without returning configuration details."""

    def unavailable(request, exc):
        logging.getLogger("uvicorn.error").warning(
            "Publication unavailable (%s)", type(exc.__cause__).__name__
        )
        if request.scope["path"] == "/api/snapshot":
            return JSONResponse(
                {"error": "Publication unavailable"}, status_code=503, headers=private
            )
        return HTMLResponse(
            "The published atlas is unavailable. Check Polaris, RustFS and the Airflow publication, then reload.",
            status_code=503,
            headers=private,
        )

    def snapshot(request):
        try:
            reader = live.current()
            info = reader.publication
            return JSONResponse(
                {
                    "snapshot": reader.snapshot,
                    "published": info["published"],
                    "end": info["end"],
                    "live": info.get("live", False),
                },
                headers=private,
            )
        except Exception as exc:
            raise PublicationUnavailable from exc

    def current_state(request):
        preferences = {
            key: unquote(request.cookies.get(f"ci_pref_{key}", ""))
            for key in remembered
        }
        if live:
            try:
                return live.resolve(app, request.query_params, preferences)
            except ValueError:
                raise
            except Exception as exc:
                raise PublicationUnavailable from exc
        return app, app.state(request.query_params, preferences), None

    def locate(params):
        """The page and view of an address. LookupError says what is unknown."""
        if id := params.get("satellite"):
            if id not in app.satellites:
                raise LookupError("Unknown satellite")
            satellite = app.satellites[id]
            if not app.satellites.notebook(id):
                raise LookupError(
                    f"No State of Health notebook is configured for {satellite.name}"
                )
            return satellite, None
        key, view = params["key"], params.get("view")
        page = pages.get(key)
        if page is None and key != app.home_id:
            raise LookupError("Unknown notebook")
        if view and not (page and page.views and view in page.views.names):
            raise LookupError("Unknown view")
        return page, view

    def remember(request):
        field = request.path_params["field"]
        try:
            page, view = locate(request.path_params)
            if field not in remembered:
                raise LookupError("Unknown preference")
        except LookupError as exc:
            return HTMLResponse(str(exc), status_code=404)
        if request.headers.get("sec-fetch-site") == "cross-site" or not remembered[
            field
        ].supplied(request.query_params):
            return HTMLResponse("Invalid preference request", status_code=400)
        try:
            _, state, _ = current_state(request)
        except ValueError as exc:
            return PlainTextResponse(str(exc), status_code=400)
        response = RedirectResponse(
            page_path(app, page, view) + state.query(shared=True),
            status_code=303,
            headers=private,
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

    def home(request):
        try:
            _, state, _ = current_state(request)
        except ValueError as exc:
            return PlainTextResponse(str(exc), status_code=400)
        first = start or app.home_id
        path = f"/{first}/" if first.startswith("soh/") else f"/p/{first}/"
        return RedirectResponse(path + state.query(), headers=private)

    def render(request):
        try:
            page, view = locate(request.path_params)
        except LookupError as exc:
            return HTMLResponse(str(exc), status_code=404)
        if view and view == page.views.default:
            # One address for each view.
            query = request.url.query
            return RedirectResponse(
                page_path(app, page) + (f"?{query}" if query else ""),
                status_code=303,
                headers=private,
            )
        try:
            current, state, selection = current_state(request)
        except ValueError as exc:
            return PlainTextResponse(str(exc), status_code=400)
        try:
            html = render_shell(current, page, state, view, selection)
        except Exception as exc:
            if not live:
                raise
            raise PublicationUnavailable from exc
        return HTMLResponse(html, headers=private)

    routes = [Route("/", home)]
    if live:
        routes.append(Route("/api/snapshot", snapshot))
    for path in ("/p/{key}/", "/p/{key}/{view}/", "/soh/{satellite}/"):
        routes.append(Route(path, render))
        routes.append(
            Route(path + "preferences/{field}/", remember, methods=["POST"]),
        )
    runtime = Route("/assets/workspace-runtime.js", workspace_runtime)
    runtime.app = Public(runtime.app)
    routes.append(runtime)
    routes.append(Mount("/assets", app=Public(Assets(directory=ASSETS))))
    if app.shell == "atlas":
        from . import imagery

        for route in imagery.routes():
            route.app = Public(route.app)
            routes.append(route)
    for path, (child, views) in studio.items():
        values = describe_path(path + "/")
        hosted = NotebookAssets(Hosted(child, lambda _, values=values: values))
        routes.append(Mount(path, app=ViewLinks(hosted, views)))
    routes.append(Mount("/", app=NotebookAssets(Hosted(ordinary, describe_path))))
    return Starlette(
        routes=routes,
        lifespan=lifespan,
        exception_handlers={PublicationUnavailable: unavailable},
    )
