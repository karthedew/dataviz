# /// script
# requires-python = ">=3.12"
# dependencies = ["opencv-python-headless==5.1.0.95", "numpy==2.5.5"]
# ///
"""Exercise the isolated imagery builder on tiny synthetic rasters without a network."""

import hashlib
import io
import json
import math
import sqlite3
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import blue_marble as bm
import cv2
import numpy as np


class BlueMarbleTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_georeferencing_all_sections_and_zooms(self):
        # Encode longitude and latitude as continuous color gradients.
        directory = self.root / "08"
        directory.mkdir()
        size = 768
        for column, letter in enumerate("ABCD"):
            for row in (0, 1):
                source = np.zeros((size, size, 3), dtype="uint8")
                source[:, :, 0] = 20 + 50 * (column + np.arange(size) / size)
                source[:, :, 1] = 20 + 100 * (row + np.arange(size)[:, None] / size)
                source[:, :, 2] = 128
                path = directory / f"{letter}{row + 1}.jpg"
                self.assertTrue(cv2.imwrite(str(path), source))

        bm.build(self.root, self.root, 8, 78, zoom=3, size=size)
        with closing(sqlite3.connect(self.root / "08.mbtiles")) as db:
            meta = dict(db.execute("SELECT * FROM metadata"))
            self.assertIn("August 2004", meta["attribution"])
            self.assertEqual(meta["scheme"], "tms")
            self.assertEqual(len(json.loads(meta["source_sha256"])), 8)
            rows = db.execute("SELECT * FROM tiles").fetchall()
        self.assertEqual(len(rows), 1 + 4 + 16 + 64)
        for z, x, y, blob in rows:
            tile = cv2.imdecode(np.frombuffer(blob, np.uint8), cv2.IMREAD_COLOR)
            self.assertEqual(tile.shape, (256, 256, 3))
            n = 1 << z
            for i in (1, 128, 254):
                east = (x + (i + 0.5) / 256) / n
                north = (y + 1 - (i + 0.5) / 256) / n
                lat = math.atan(math.sinh(math.pi * (2 * north - 1)))
                expected = [20 + east * 200, 120 - lat * 200 / math.pi, 128]
                np.testing.assert_allclose(tile[i, i], expected, atol=6)
        with self.assertRaises(FileExistsError):
            bm.build(self.root, self.root, 8, 78, zoom=3, size=size)

    def test_missing_sources_never_publish_an_incomplete_archive(self):
        with self.assertRaises(FileNotFoundError):
            bm.build(self.root, self.root, 1, 78, zoom=3, size=768)
        self.assertFalse(list(self.root.iterdir()))

    def test_download_checks_month_and_checksum(self):
        data = b"fake-JPEG"
        checksum = hashlib.sha256(data).hexdigest()
        checks = "\n".join(f"{checksum}  01/{x}{y}.jpg" for x in "ABCD" for y in [1, 2])

        def response(url, timeout):
            self.assertIn("/january/world.topo.bathy.200401.3x21600x21600.", url)
            stream = io.BytesIO(data)
            stream.headers = (
                {} if url.endswith("1.jpg") else {"Content-Length": str(len(data))}
            )
            return stream

        with (
            patch.object(bm, "urlopen", response),
            patch.object(Path, "read_text", return_value=checks),
        ):
            bm.download(self.root, 1)
            self.assertEqual(len(list((self.root / "01").glob("*.jpg"))), 8)
            data = b"corrupt-JPEG"
            other = self.root / "retry"
            other.mkdir()
            with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                bm.download(other, 1)

    def test_all_download_resumes_by_month_and_preserves_existing_files(self):
        jpeg = cv2.imencode(".jpg", np.zeros((16, 16, 3), dtype="uint8"))[1].tobytes()
        expected = {
            f"{x}{y}.jpg": hashlib.sha256(jpeg).hexdigest()
            for x in "ABCD"
            for y in (1, 2)
        }
        downloads = []
        scratch = []

        def fetch(directory, month):
            self.assertFalse(any(p.exists() for p in scratch))
            scratch.append(directory)
            downloads.append(month)
            if downloads == [1, 2, 3]:
                raise OSError("interrupted")
            sources = directory / f"{month:02d}"
            sources.mkdir()
            for name in expected:
                (sources / name).write_bytes(jpeg)

        args = ["--all", "--download", "--output", str(self.root)]
        with (
            patch.object(bm, "download", fetch),
            patch.object(bm, "source_hashes", return_value=expected),
            patch.object(bm, "ZOOM", 3),
            patch.object(bm, "build", partial(bm.build, zoom=3, size=16)),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            with self.assertRaisesRegex(OSError, "interrupted"):
                bm.main(args)
            self.assertFalse((self.root / "03.mbtiles").exists())
            bm.main(args)
            self.assertEqual(downloads, [1, 2, 3, *range(3, 13)])
            self.assertFalse(any(p.exists() for p in scratch))
            self.assertEqual(len(list(self.root.glob("*.mbtiles"))), 12)

            # Mismatched options and damaged archives must never be replaced.
            with self.assertRaises(SystemExit):
                bm.main([*args, "--quality", "90"])
            target = self.root / "01.mbtiles"
            with closing(sqlite3.connect(target)) as db, db:
                db.execute("DELETE FROM tiles WHERE zoom_level=2")
            original = target.read_bytes()
            with self.assertRaises(SystemExit):
                bm.main(args)
            self.assertEqual(target.read_bytes(), original)

    def test_pinned_sources_cover_all_months(self):
        digests = [
            value for m in range(1, 13) for value in bm.source_hashes(m).values()
        ]
        self.assertEqual(len(set(digests)), 96)
        for digest in digests:
            self.assertRegex(digest, r"^[a-f0-9]{64}$")


if __name__ == "__main__":
    unittest.main()
