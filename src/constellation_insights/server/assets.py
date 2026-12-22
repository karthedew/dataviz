"""Cache application assets and compress notebook asset responses.

Content-addressed URLs may be retained for a year. Other URLs revalidate, so an
edited asset is visible after a reload. Static compression happens once per file
version in a worker thread; session files retain streaming delivery. Byte ranges
keep their original uncompressed response.
"""

import gzip
import hashlib
from functools import lru_cache
from pathlib import Path

import anyio
from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, Response
from starlette.staticfiles import NotModifiedResponse, StaticFiles

_TEXT = {".css", ".js", ".json", ".svg"}
_IMMUTABLE = "public, max-age=31536000, immutable"
_REVALIDATE = "public, max-age=0, must-revalidate"


class NotebookAssets:
    """Compress Studio/Marimo files at the application boundary.

    Studio can start kernels without host metadata, so some assets use session
    files. Compress their existing responses without changing access checks,
    lifetime, or cache policy. Notebook APIs and streams pass through untouched.
    """

    def __init__(self, app):
        self.app = app
        self.compressed = GZipMiddleware(app, minimum_size=1024, compresslevel=3)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        headers = Headers(scope=scope)
        is_asset = "/@file/" in path or "/_marimo-studio/assets/" in path
        is_text = Path(path).suffix.lower() in _TEXT | {".html"}
        if (
            not (is_asset and is_text)
            or scope.get("method") not in {"GET", "HEAD"}
            or "range" in headers
        ):
            await self.app(scope, receive, send)
            return

        async def encoded(message):
            if message["type"] == "http.response.start":
                outgoing = MutableHeaders(scope=message)
                # Empty conditional responses and HEAD bypass gzip's body-based
                # Vary handling, but still describe an encoding-dependent asset.
                vary = {
                    value.strip().lower()
                    for value in outgoing.get("vary", "").split(",")
                }
                if not vary.intersection({"*", "accept-encoding"}):
                    outgoing.add_vary_header("Accept-Encoding")
                if outgoing.get("content-encoding") == "gzip":
                    # The representation changed, but its semantic validator did
                    # not. A weak ETag still permits safe conditional requests.
                    if etag := outgoing.get("etag"):
                        outgoing["etag"] = "W/" + etag.removeprefix("W/")
                    if "accept-ranges" in outgoing:
                        del outgoing["accept-ranges"]
            await send(message)

        if scope["method"] == "HEAD":
            await self.app(scope, receive, encoded)
            return
        # Starlette's gzip selector checks for a substring; normalize negotiation
        # so an explicit q=0 is honored and a wildcard can select gzip.
        normalized = MutableHeaders(raw=list(scope["headers"]))
        normalized["accept-encoding"] = (
            "gzip" if _accepts_gzip(headers.get("accept-encoding", "")) else "identity"
        )
        await self.compressed({**scope, "headers": normalized.raw}, receive, encoded)


def _accepts_gzip(value):
    choices = {}
    for item in value.lower().split(","):
        name, *options = item.strip().split(";")
        quality = 1.0
        for option in options:
            if option.strip().startswith("q="):
                try:
                    quality = float(option.strip()[2:])
                except ValueError:
                    quality = 0
        choices[name] = quality
    return choices.get("gzip", choices.get("*", 0)) > 0


@lru_cache(maxsize=64)
def _file(path, modified, size):
    # Modification time and size are part of the cache key, including in dev.
    data = Path(path).read_bytes()
    revision = hashlib.sha256(data).hexdigest()[:12]
    compressed = (
        gzip.compress(data, compresslevel=6, mtime=0)
        if Path(path).suffix in _TEXT and size >= 1024
        else None
    )
    return revision, compressed


def _cache_control(request, revision):
    return _IMMUTABLE if request.query_params.get("v") == revision else _REVALIDATE


class Assets(StaticFiles):
    """StaticFiles with compressed text and verified content-addressed caching."""

    def file_response(self, full_path, stat_result, scope, status_code=200):
        # Decide conditional requests after selecting the response encoding.
        return FileResponse(full_path, status_code=status_code, stat_result=stat_result)

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if not isinstance(response, FileResponse):
            return response
        return await anyio.to_thread.run_sync(self._prepare, response, Request(scope))

    def _prepare(self, response, request):
        is_text = Path(response.path).suffix in _TEXT
        response.headers["cache-control"] = _REVALIDATE
        if is_text:
            response.headers["vary"] = "Accept-Encoding"
        compressed = None
        if request.query_params.get("v") or (
            is_text and _accepts_gzip(request.headers.get("accept-encoding", ""))
        ):
            stat = response.stat_result
            revision, compressed = _file(response.path, stat.st_mtime_ns, stat.st_size)
            response.headers["cache-control"] = _cache_control(request, revision)
        if (
            compressed is not None
            and "range" not in request.headers
            and _accepts_gzip(request.headers.get("accept-encoding", ""))
        ):
            headers = dict(response.headers)
            headers.pop("content-length")
            headers.pop("accept-ranges", None)
            headers["content-encoding"] = "gzip"
            headers["etag"] = f'"{revision}-gzip"'
            response = Response(compressed, headers=headers)
        if self.is_not_modified(response.headers, request.headers):
            return NotModifiedResponse(response.headers)
        if request.method == "HEAD" and not isinstance(response, FileResponse):
            response.body = b""
        return response


@lru_cache(maxsize=2)
def _runtime(data):
    return gzip.compress(data, compresslevel=6, mtime=0)


def workspace_runtime(request):
    """One shared script, independent of any notebook session or user state."""
    from ..ui.linked import runtime_bundle

    data, revision = runtime_bundle()
    encoded = _accepts_gzip(request.headers.get("accept-encoding", ""))
    headers = {
        "cache-control": _cache_control(request, revision),
        "etag": f'"{revision}{"-gzip" if encoded else ""}"',
        "vary": "Accept-Encoding",
    }
    if encoded:
        headers["content-encoding"] = "gzip"
    etags = request.headers.get("if-none-match", "").split(",")
    if any(tag.strip().removeprefix("W/") in {"*", headers["etag"]} for tag in etags):
        return NotModifiedResponse(headers)
    response = Response(
        _runtime(data) if encoded else data,
        media_type="text/javascript",
        headers=headers,
    )
    if request.method == "HEAD":
        response.body = b""
    return response
