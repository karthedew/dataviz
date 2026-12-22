"""Serve configured MBTiles archives on the application origin."""

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from ..geography.imagery import Archive, archives


def _route(archive: Archive) -> Route:
    def serve(request: Request) -> Response:
        data = archive.tile(*(request.path_params[key] for key in ("z", "x", "y")))
        if data is None:
            return Response(status_code=404)
        return Response(
            data,
            media_type=archive.mime,
            headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-cache"},
        )

    return Route(archive.prefix + "/{z:int}/{x:int}/{y:int}", serve)


def routes() -> list[Route]:
    """Bind each known archive directly; URLs select tiles, never files."""
    return [_route(archive) for archive in archives()]
