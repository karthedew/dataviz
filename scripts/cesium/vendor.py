"""Rebuild CesiumJS for the dashboard server and single-file marimo figures.

From the project root, run

    mkdir -p .local/cesium
    npm pack cesium@1.148.1 --pack-destination .local/cesium --cache .local/npm-cache
    python scripts/cesium/vendor.py

Check worker selection and the XYS adapter against Cesium's unminified source
when updating the pinned release. The npm browser build includes its workers.
The Moon texture is copied unchanged; retain its third-party credit in CREDITS.md.
"""

import base64
import hashlib
import json
import struct
import tarfile
from pathlib import Path

VERSION = "1.148.1"
SHA256 = "296007749d5e2bc6797636d01aa37069dead33e1426bb945ddfbb411eab9c5c0"
ROOT = Path(__file__).resolve().parents[2]
VENDOR = ROOT / "src/constellation_insights/assets/vendor"
TEXTURES = ROOT / "src/constellation_insights/assets/textures"


def browser_build(source: str) -> str:
    # srcdoc inherits its parent's base URL but its location is about:srcdoc.
    # Cesium's origin check consequently dispatches a module URL instead of
    # the bundled blob. Move the existing inline-worker branch ahead of it.
    start = source.index('if(!n&&typeof CESIUM_WORKERS<"u")')
    end = source.index("if(r=e,n||", start)
    check = source.rindex("if(ET(e))s=e;", 0, start)
    assert 0 < start - check < 250 and 0 < end - start < 200
    assert "</script" not in source.lower()
    # A file:// document has an opaque origin. Chromium can start its blob
    # worker but rejects importScripts() of a second blob from that worker.
    # Include the bundled code and entry point together in the first blob.
    inline = source[start:end]
    nested = 'importScripts("${j8(CESIUM_WORKERS)}");'
    assert inline.count(nested) == 1
    return (
        "/* Constellation Insights: single-blob workers for srcdoc and file URLs. */\n"
        + source[:check]
        + inline.replace(nested, "${CESIUM_WORKERS}")
        + source[check:start]
        + source[end:]
    )


def main() -> None:
    package = f"cesium-{VERSION}.tgz"
    archive = ROOT / ".local/cesium" / package
    if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA256:
        raise ValueError(f"Unexpected checksum for {archive}")
    with tarfile.open(archive) as tar:

        def read(path: str) -> str:
            return tar.extractfile("package/" + path).read().decode()

        bundle = browser_build(read("Build/Cesium/Cesium.js"))
        moon = tar.extractfile(
            "package/Build/Cesium/Assets/Textures/moonSmall.jpg"
        ).read()
        notice = (
            f"CesiumJS {VERSION} · https://registry.npmjs.org/cesium/-/{package}\n"
            f"SHA-256 {SHA256}\n"
            "Build/Cesium/Cesium.js with inline workers for frames and file URLs.\n"
            "Build/Cesium/Assets/IAU2006_XYS encoded as little-endian doubles.\n\n"
            + read("LICENSE.md")
        )
        assert "-->" not in notice
        chunks = []
        for i in range(28):
            table = json.loads(
                read(f"Build/Cesium/Assets/IAU2006_XYS/IAU2006_XYS_{i}.json")
            )
            samples = table["samples"]
            assert table["startIndex"] == i * 1000
            assert len(samples) == 3 * table["numberOfSamples"]
            values = struct.pack(f"<{len(samples)}d", *samples)
            chunks.append(base64.b64encode(values).decode())

    adapter = Path(__file__).with_name("assets.js").read_text()
    adapter = adapter.replace("/* XYS */ []", json.dumps(chunks, indent=2))
    VENDOR.mkdir(exist_ok=True)
    (VENDOR / "cesium.js").write_text(bundle)
    (VENDOR / "cesium-assets.js").write_text(adapter)
    (VENDOR / "cesium.LICENSE").write_text(notice)
    TEXTURES.mkdir(exist_ok=True)
    (TEXTURES / "moon.jpg").write_bytes(moon)


if __name__ == "__main__":
    main()
