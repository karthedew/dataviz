"""Browser delivery keeps bytes reusable without caching stale development files."""

import asyncio
import gzip
import hashlib

import pytest
from starlette.applications import Starlette
from starlette.routing import Mount, Route

from constellation_insights.server.application import Public
from constellation_insights.server.assets import Assets, workspace_runtime
from constellation_insights.ui.linked import runtime_bundle


def request(app, path="/assets/code.js", *, query="", headers=None, method="GET"):
    messages = []

    async def send(message):
        messages.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "method": method,
        "path": path,
        "query_string": query.encode(),
        "headers": [(k.encode(), v.encode()) for k, v in (headers or {}).items()],
    }
    asyncio.run(app(scope, None, send))
    return (
        messages[0]["status"],
        {k.decode(): v.decode() for k, v in messages[0]["headers"]},
        b"".join(message.get("body", b"") for message in messages[1:]),
    )


@pytest.fixture
def asset(tmp_path):
    data = b"const observation = {id: 'known', value: 12};\n" * 200
    path = tmp_path / "code.js"
    path.write_bytes(data)
    app = Starlette(routes=[Mount("/assets", Public(Assets(directory=tmp_path)))])
    revision = hashlib.sha256(data).hexdigest()[:12]
    return app, path, data, revision


def test_versioned_text_compresses_to_the_same_bytes_and_reuses_its_response(asset):
    app, _, data, revision = asset
    query = f"v={revision}"
    status, headers, body = request(
        app, query=query, headers={"accept-encoding": "gzip"}
    )
    assert status == 200 and gzip.decompress(body) == data
    assert len(body) < len(data) // 10
    assert headers["content-type"].startswith("text/javascript")
    assert headers["cache-control"] == "public, max-age=31536000, immutable"
    assert headers["vary"] == "Accept-Encoding"
    assert headers["access-control-allow-origin"] == "*"
    assert headers["content-encoding"] == "gzip"
    status, cached, body = request(
        app,
        query=query,
        headers={"accept-encoding": "gzip", "if-none-match": headers["etag"]},
    )
    assert status == 304 and body == b""
    assert cached["etag"] == headers["etag"]
    assert cached["cache-control"] == headers["cache-control"]
    assert cached["vary"] == headers["vary"]
    assert cached["access-control-allow-origin"] == "*"


def test_unversioned_and_incorrect_revision_urls_revalidate(asset):
    app, _, data, _ = asset
    for query in ("", "v=outdated"):
        status, headers, body = request(app, query=query)
        assert status == 200 and body == data
        assert headers["cache-control"] == "public, max-age=0, must-revalidate"


def test_encodings_have_distinct_etags_and_head_keeps_length(asset):
    app, _, data, _ = asset
    _, identity, _ = request(app)
    status, encoded, body = request(
        app, headers={"accept-encoding": "gzip", "if-none-match": identity["etag"]}
    )
    assert status == 200 and gzip.decompress(body) == data
    assert encoded["etag"] != identity["etag"]
    status, headers, body = request(
        app, headers={"accept-encoding": "gzip"}, method="HEAD"
    )
    assert status == 200 and body == b""
    assert headers["content-length"] == encoded["content-length"]
    status, _, body = request(app, headers={"if-none-match": encoded["etag"]})
    assert status == 200 and body == data


def test_byte_ranges_keep_native_file_semantics(asset):
    app, _, data, _ = asset
    status, headers, body = request(
        app, headers={"accept-encoding": "gzip", "range": "bytes=0-15"}
    )
    assert status == 206 and body == data[:16]
    assert "content-encoding" not in headers
    assert headers["content-range"] == f"bytes 0-15/{len(data)}"


@pytest.mark.parametrize(
    "encoding,compressed",
    [
        ("gzip", True),
        ("br, gzip;q=0.8", True),
        ("*", True),
        ("gzip;q=0", False),
        ("gzip;q=0, *;q=1", False),
        ("br", False),
    ],
)
def test_encoding_negotiation_respects_an_explicit_gzip_refusal(
    asset, encoding, compressed
):
    app, _, data, _ = asset
    _, headers, body = request(app, headers={"accept-encoding": encoding})
    assert (headers.get("content-encoding") == "gzip") is compressed
    assert (gzip.decompress(body) if compressed else body) == data


def test_compression_is_reused_until_the_file_changes(asset, monkeypatch):
    app, path, data, revision = asset
    original = gzip.compress
    calls = []

    def record(data, **kwargs):
        calls.append(data)
        return original(data, **kwargs)

    monkeypatch.setattr(gzip, "compress", record)
    for _ in range(2):
        request(app, headers={"accept-encoding": "gzip"})
    assert calls == [data]
    replacement = data + b"const newMeasurement = 3;\n"
    path.write_bytes(replacement)
    status, headers, body = request(
        app, query=f"v={revision}", headers={"accept-encoding": "gzip"}
    )
    assert status == 200 and gzip.decompress(body) == replacement
    assert "immutable" not in headers["cache-control"]
    assert calls == [data, replacement]


def test_images_remain_uncompressed_and_native_lookup_rejects_outside_files(tmp_path):
    data = b"already compressed image bytes"
    (tmp_path / "image.webp").write_bytes(data)
    app = Starlette(routes=[Mount("/assets", Public(Assets(directory=tmp_path)))])
    revision = hashlib.sha256(data).hexdigest()[:12]
    status, headers, body = request(
        app,
        "/assets/image.webp",
        query=f"v={revision}",
        headers={"accept-encoding": "gzip"},
    )
    assert status == 200 and body == data
    assert "content-encoding" not in headers
    assert "immutable" in headers["cache-control"]
    assert request(app, "/assets/../outside.js")[0] == 404


def test_shared_runtime_delivers_the_same_script_with_cache_and_cors():
    route = Route("/assets/workspace-runtime.js", workspace_runtime)
    route.app = Public(route.app)
    app = Starlette(routes=[route])
    source, revision = runtime_bundle()
    path, query = "/assets/workspace-runtime.js", f"v={revision}"
    status, headers, body = request(
        app, path, query=query, headers={"accept-encoding": "gzip"}
    )
    assert status == 200 and gzip.decompress(body) == source
    assert headers["content-type"].startswith("text/javascript")
    assert headers["cache-control"] == "public, max-age=31536000, immutable"
    assert headers["access-control-allow-origin"] == "*"
    status, cached, body = request(
        app,
        path,
        query=query,
        headers={"accept-encoding": "gzip", "if-none-match": f"W/{headers['etag']}"},
    )
    assert status == 304 and body == b""
    assert cached["etag"] == headers["etag"]
    assert cached["access-control-allow-origin"] == "*"
    status, head, body = request(
        app, path, query=query, method="HEAD", headers={"accept-encoding": "gzip"}
    )
    assert status == 200 and body == b""
    assert head["content-length"] == headers["content-length"]
