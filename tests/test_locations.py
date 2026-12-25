"""Named locations: folders such as an NFS share, and S3 buckets."""

import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import h5py
import icechunk as ic
import numpy as np
import pytest

from constellation_data.storage.locations import load_locations, location

ROOT = Path(__file__).resolve().parents[1]


def write_hdf5(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with h5py.File(path, "w") as file:
        file["time"] = np.arange(50_000)
        file["power"] = np.arange(50_000) / 10
        file["power"].attrs["units"] = "MW"
    return path


def declare(root, text):
    (root / "storage.toml").write_text(text)
    return root


@pytest.fixture
def share(tmp_path):
    write_hdf5(tmp_path / "share/2026/12/pass_2.h5")
    write_hdf5(tmp_path / "share/2026/12/pass_1.h5")
    (tmp_path / "share/2026/12/notes.txt").write_text("calibration")
    return declare(tmp_path, '[campaign]\npath = "share"\n')


def check(place):
    assert place.files("2026/12", match="*.h5") == [
        "2026/12/pass_1.h5",
        "2026/12/pass_2.h5",
    ]
    assert len(place.files()) == 3
    assert place.open("2026/12/notes.txt").read() == b"calibration"
    with place.hdf5("2026/12/pass_1.h5") as file:
        assert file["power"][100:103].tolist() == [10.0, 10.1, 10.2]
        assert file["power"].attrs["units"] == "MW"


def test_a_folder_reads_hdf5(share):
    check(location("campaign", share))


def test_one_computer_can_mount_a_share_elsewhere(share, monkeypatch):
    (share / "share").rename(share / "mounted")
    with pytest.raises(FileNotFoundError, match="campaign: .*mount it"):
        location("campaign", share).files()
    monkeypatch.setenv(
        "CONSTELLATION_INSIGHTS_LOCATION_CAMPAIGN", str(share / "mounted")
    )
    check(location("campaign", share))


@pytest.mark.parametrize("path", ["../secret", "/etc/hosts", "2026/../../x", ""])
def test_a_path_stays_inside_its_location(share, path):
    with pytest.raises(ValueError, match="inside the location"):
        location("campaign", share).open(path)


def test_a_folder_opens_an_icechunk_repository(share):
    ic.Repository.create(ic.local_filesystem_storage(str(share / "share/repo")))
    repo = location("campaign", share).icechunk("repo")
    assert repo.list_branches() == {"main"}


@pytest.fixture
def bucket(share):
    """A small S3 service over the shared folder. It records what it was asked."""
    top, asked = share / "share", []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, body, **headers):
            self.send_response(status)
            for name, value in {"Content-Length": len(body), **headers}.items():
                self.send_header(name.replace("_", "-"), str(value))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_GET(self):
            url = urlsplit(self.path)
            asked.append((self.command, dict(self.headers)))
            key = unquote(url.path).removeprefix("/archive").strip("/")
            facts = {"Last_Modified": "Tue, 15 Dec 2026 07:00:00 GMT", "ETag": '"1"'}
            if not key:
                prefix = parse_qs(url.query).get("prefix", [""])[0]
                names = sorted(
                    "raw/" + p.relative_to(top).as_posix()
                    for p in top.rglob("*")
                    if p.is_file()
                )
                items = "".join(
                    f"<Contents><Key>{n}</Key><Size>1</Size><ETag>1</ETag>"
                    "<LastModified>2026-12-15T07:00:00.000Z</LastModified></Contents>"
                    for n in names
                    if n.startswith(prefix)
                )
                body = (
                    '<?xml version="1.0"?><ListBucketResult><IsTruncated>false'
                    f"</IsTruncated>{items}</ListBucketResult>"
                )
                return self.reply(200, body.encode(), Content_Type="application/xml")
            body = (top / key.removeprefix("raw/")).read_bytes()
            if span := re.match(r"bytes=(\d+)-(\d+)", self.headers.get("Range", "")):
                first, last = int(span[1]), min(int(span[2]), len(body) - 1)
                facts["Content_Range"] = f"bytes {first}-{last}/{len(body)}"
                return self.reply(206, body[first : last + 1], **facts)
            return self.reply(200, body, **facts)

        do_HEAD = do_GET

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    text = (
        f'[archive]\nurl = "s3://archive/raw"\nregion = "us-east-1"\n'
        f'endpoint = "http://127.0.0.1:{server.server_port}"\ncredentials = "%s"\n'
    )
    yield share, text, asked
    server.shutdown()
    server.server_close()


def test_a_bucket_reads_hdf5_without_an_account(bucket):
    root, text, asked = bucket
    check(location("archive", declare(root, text % "anonymous")))
    assert not any("authorization" in map(str.lower, headers) for _, headers in asked)


def test_keys_come_from_the_named_variables(bucket, monkeypatch):
    root, text, asked = bucket
    place = location("archive", declare(root, text % "env:ARCHIVE"))
    with pytest.raises(LookupError, match="archive: set ARCHIVE_ACCESS_KEY_ID and"):
        place.files()
    monkeypatch.setenv("ARCHIVE_ACCESS_KEY_ID", "reader")
    monkeypatch.setenv("ARCHIVE_SECRET_ACCESS_KEY", "not-shown")
    check(place)
    sent = [{k.lower(): v for k, v in headers.items()} for _, headers in asked]
    assert all("Credential=reader/" in headers["authorization"] for headers in sent)
    assert "not-shown" not in repr(place) + repr(sent)


def test_a_large_bucket_file_is_read_in_parts(bucket):
    root, text, asked = bucket
    path = root / "share/large.h5"
    with h5py.File(path, "w") as file:
        file["rows"] = np.arange(3_000_000)
    with location("archive", declare(root, text % "anonymous")).hdf5("large.h5") as f:
        assert f["rows"][-3:].tolist() == [2_999_997, 2_999_998, 2_999_999]
    reads = [h for method, h in asked if method == "GET"]
    assert reads and len(reads) < 8 and path.stat().st_size > 20 * (1 << 20)


@pytest.mark.parametrize(
    "text,problem",
    [
        ('[Bad]\npath = "x"', "Bad: use lowercase"),
        ('[a]\npath = "x"\nurl = "s3://b"', "a: needs either path"),
        ('[a]\npath = "x"\nregion = "r"', "a: a folder takes only path"),
        ('[a]\nurl = "https://b"', "a: url must look like"),
        ('[a]\nurl = "s3://b"', "a: credentials must be"),
        ('[a]\nurl = "s3://b"\nsecret_key = "x"', "a: unknown secret_key. Keys"),
        ("[a", "storage.toml: "),
    ],
)
def test_problems_name_the_location(tmp_path, text, problem):
    found, problems = load_locations(declare(tmp_path, text))
    assert not found and len(problems) == 1 and problem in problems[0]
    with pytest.raises(ValueError, match="storage.toml"):
        location("a", tmp_path)


def test_an_unknown_name_lists_the_known_ones(share):
    with pytest.raises(LookupError, match="no location 'campain'. It lists campaign"):
        location("campain", share)


def test_the_repository_locations_are_valid():
    found, problems = load_locations(ROOT)
    assert problems == [] and {"noaa_goes19", "samples"} <= found.keys()
    assert "samples/weather.json" in location("samples", ROOT).files("samples")
