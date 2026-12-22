import gzip
import threading
import time
from datetime import UTC, datetime, timedelta
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from xml.sax.saxutils import escape

import numpy as np
import pytest

from constellation_insights.collection import fetch
from constellation_insights.config.declare import Column, Dataset, Request

HOSTS = ("feed.example.gov", "files.example.gov", "bucket.s3.amazonaws.com")


class Feed:
    """A local server that answers for every host, so no test leaves the machine."""

    def __init__(self):
        self.answers = {}
        self.asked = []  # (host, path with query, headers)
        feed = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):
                host = self.headers["Host"]
                feed.asked.append((host, self.path, dict(self.headers)))
                answer = feed.answers.get(host + self.path.partition("?")[0], (404,))
                if callable(answer):
                    answer = answer(self)
                if answer is None:
                    return
                status, body, headers = answer + (b"", {})[len(answer) - 1 :]
                self.send_response(status)
                for name, value in {"Content-Length": len(body), **headers}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        # A client that hangs up early is part of several tests.
        self.server.handle_error = lambda *_: None
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, args=(0.01,)).start()

    def connect(self, host, timeout):
        """Stands in for HTTPSConnection. Everything above TLS is the real code."""
        connection = HTTPConnection(host, timeout=timeout)
        connection._create_connection = lambda _, *rest: _dial(self.port, *rest)
        return connection

    def bucket(self, name, objects, page=2):
        """Serve {key: (body, published)} the way S3 lists and returns it."""
        host = f"{name}.s3.amazonaws.com"

        def listing(handler):
            query = {k: v[0] for k, v in parse_qs(urlsplit(handler.path).query).items()}
            after = query.get("continuation-token") or query.get("start-after", "")
            keys = sorted(k for k in objects if k.startswith(query["prefix"]))
            keys = [key for key in keys if key > after]
            shown, more = keys[:page], len(keys) > page
            body = "".join(
                f"<Contents><Key>{escape(key)}</Key>"
                f"<LastModified>{objects[key][1]:%Y-%m-%dT%H:%M:%S.000Z}</LastModified>"
                f"<Size>{len(objects[key][0])}</Size></Contents>"
                for key in shown
            )
            token = f"<NextContinuationToken>{escape(shown[-1])}" if more else ""
            token += "</NextContinuationToken>" if more else ""
            text = (
                '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                f"<IsTruncated>{str(more).lower()}</IsTruncated>{token}{body}"
                "</ListBucketResult>"
            )
            return 200, text.encode()

        self.answers[f"{host}/"] = listing
        for key, (body, _) in objects.items():
            self.answers[f"{host}/{key}"] = (200, body)

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def _dial(port, timeout, source_address):
    import socket

    return socket.create_connection(("127.0.0.1", port), timeout, source_address)


@pytest.fixture
def feed(monkeypatch):
    feed = Feed()
    monkeypatch.setattr(fetch, "HTTPSConnection", feed.connect)
    yield feed
    feed.close()


@pytest.fixture
def client(feed, tmp_path):
    client = fetch.Client(HOSTS, tmp_path, budget=100_000, timeout=timedelta(seconds=5))
    yield client
    client.close()


URL = "https://feed.example.gov/data.json"


def test_a_redirect_to_an_undeclared_host_fails_before_it_is_asked(feed, client):
    feed.answers["feed.example.gov/data.json"] = (
        302,
        b"",
        {"Location": "https://login.example.com/data.json"},
    )
    with pytest.raises(fetch.FetchError, match=r"login\.example\.com.*hosts"):
        client.get(URL)
    assert [host for host, *_ in feed.asked] == ["feed.example.gov"]


@pytest.mark.parametrize(
    "target",
    [
        "http://files.example.gov/x",
        "https://user:word@files.example.gov/x",
        "https://files.example.gov:8443/x",
    ],
)
def test_a_redirect_must_stay_on_plain_https(feed, client, target):
    feed.answers["feed.example.gov/data.json"] = (301, b"", {"Location": target})
    with pytest.raises(fetch.FetchError, match="not a plain HTTPS address"):
        client.get(URL)


def test_a_redirect_to_a_declared_host_is_followed(feed, client):
    feed.answers["feed.example.gov/data.json"] = (
        307,
        b"moved",
        {"Location": "https://files.example.gov/today.json"},
    )
    feed.answers["files.example.gov/today.json"] = (200, b"[]")
    response = client.get(URL)
    assert response.path.read_bytes() == b"[]"
    assert client.requests == [
        (URL, 307),
        ("https://files.example.gov/today.json", 200),
    ]


def test_endless_redirects_fail(feed, client):
    feed.answers["feed.example.gov/data.json"] = (302, b"", {"Location": URL})
    with pytest.raises(fetch.FetchError, match="redirects more than"):
        client.get(URL)


def test_requests_carry_no_credentials(feed, client, monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIAEXAMPLE")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "example")
    feed.answers["feed.example.gov/data.json"] = (200, b"[]")
    client.get(URL)
    assert feed.asked[0][2] == {
        "Host": "feed.example.gov",
        "User-Agent": "orbital-notebooks/0.1",
        "Accept-Encoding": "gzip",
    }


@pytest.mark.parametrize("status", [401, 402, 403])
def test_a_refused_request_is_blocked(feed, client, status):
    feed.answers["feed.example.gov/data.json"] = (status, b"no")
    with pytest.raises(fetch.Blocked, match=str(status)):
        client.get(URL)


def test_a_charged_request_is_blocked(feed, client):
    feed.answers["feed.example.gov/data.json"] = (
        200,
        b"[]",
        {"x-amz-request-charged": "requester"},
    )
    with pytest.raises(fetch.Blocked, match="charges"):
        client.get(URL)


def test_a_server_error_is_not_a_block(feed, client):
    feed.answers["feed.example.gov/data.json"] = (503,)
    with pytest.raises(fetch.FetchError, match="503") as caught:
        client.get(URL)
    assert not isinstance(caught.value, fetch.Blocked)


def test_a_body_larger_than_the_budget_is_not_read(feed, client):
    feed.answers["feed.example.gov/data.json"] = (200, b"x" * 100_001)
    with pytest.raises(fetch.OverBudget, match="max_mb_per_run"):
        client.get(URL)
    assert client.bytes == 0


def test_a_body_without_a_length_stops_at_the_budget(feed, client):
    def endless(handler):
        handler.send_response(200)
        handler.send_header("Transfer-Encoding", "chunked")
        handler.end_headers()
        try:
            while True:
                handler.wfile.write(b"1000\r\n" + b"x" * 4096 + b"\r\n")
        except OSError:
            handler.close_connection = True

    feed.answers["feed.example.gov/data.json"] = endless
    with pytest.raises(fetch.OverBudget):
        client.get(URL)
    assert 100_000 < client.bytes < 200_000


def test_the_budget_also_limits_what_a_packed_body_unpacks_to(feed, client):
    packed = gzip.compress(b"0" * 5_000_000)
    assert len(packed) < 10_000
    feed.answers["feed.example.gov/data.json"] = (
        200,
        packed,
        {"Content-Encoding": "gzip"},
    )
    with pytest.raises(fetch.OverBudget):
        client.get(URL)


def test_the_budget_covers_all_requests_together(feed, client):
    feed.answers["feed.example.gov/data.json"] = (200, b"x" * 60_000)
    client.get(URL)
    with pytest.raises(fetch.OverBudget):
        client.get(URL)


def test_a_gzip_body_is_unpacked_and_counted_as_sent(feed, client):
    packed = gzip.compress(b"[1, 2]" * 1000)
    feed.answers["feed.example.gov/data.json"] = (
        200,
        packed,
        {"Content-Encoding": "gzip"},
    )
    assert client.get(URL).path.read_bytes() == b"[1, 2]" * 1000
    assert client.bytes == len(packed)


@pytest.mark.parametrize("packing", ["identity", "gzip"])
def test_a_body_cut_short_fails(feed, client, packing):
    body = gzip.compress(bytes(range(256)) * 20) if packing == "gzip" else b"x" * 500

    def cut(handler):
        handler.send_response(200)
        handler.send_header("Content-Encoding", packing)
        if packing == "identity":
            handler.send_header("Content-Length", len(body))
        handler.end_headers()
        handler.wfile.write(body[:100])
        handler.close_connection = True

    feed.answers["feed.example.gov/data.json"] = cut
    with pytest.raises(fetch.FetchError, match="ended before"):
        client.get(URL)


def test_a_body_that_trickles_in_runs_out_of_time(feed, tmp_path):
    def trickle(handler):
        handler.send_response(200)
        handler.send_header("Content-Length", 1000)
        handler.end_headers()
        try:
            for _ in range(100):
                handler.wfile.write(b"x" * 10)
                time.sleep(0.05)
        except OSError:
            handler.close_connection = True

    feed.answers["feed.example.gov/data.json"] = trickle
    client = fetch.Client(
        HOSTS, tmp_path, budget=10_000, timeout=timedelta(seconds=0.3)
    )
    started = time.monotonic()
    with pytest.raises(fetch.FetchError, match="took longer"):
        client.get(URL)
    assert time.monotonic() - started < 2


def test_an_unchanged_file_is_not_sent_again(feed, client):
    def conditional(handler):
        if handler.headers["If-None-Match"] == '"one"':
            return 304, b"", {"ETag": '"one"'}
        return 200, b"[]", {"ETag": '"one"', "Last-Modified": "a date"}

    feed.answers["feed.example.gov/data.json"] = conditional
    first = client.get(URL)
    second = client.get(URL, etag=first.etag, modified=first.modified)
    assert first.path and second.path is None
    assert feed.asked[1][2]["If-Modified-Since"] == "a date"


def test_a_connection_the_server_dropped_is_opened_again(feed, client):
    def drop_later(handler):
        # Says nothing about closing, as a server does when it is idle for long.
        handler.close_connection = True
        return 200, b"[]"

    feed.answers["feed.example.gov/data.json"] = drop_later
    client.get(URL)
    time.sleep(0.1)
    assert client.get(URL).path.read_bytes() == b"[]"


def test_a_listing_is_read_to_its_end(feed, client):
    published = datetime(2026, 12, 16, 12, 0, 26, tzinfo=UTC)
    feed.bucket("bucket", {f"a/{i}": (b"x" * i, published) for i in range(5)})
    found = client.list("bucket", "a/")
    assert [(o.key, o.bytes) for o in found] == [(f"a/{i}", i) for i in range(5)]
    assert found[0].received == published
    assert found[0].url == "https://bucket.s3.amazonaws.com/a/0"
    assert len(feed.asked) == 3
    assert [o.key for o in client.list("bucket", "a/", after="a/2")] == ["a/3", "a/4"]


def at(*parts):
    return datetime(*parts, tzinfo=UTC)


# Names copied from the public buckets on 17 December 2026.
@pytest.mark.parametrize(
    ("names", "key", "start", "end", "created"),
    [
        (
            "goes_r",
            "GLM-L2-LCFA/2026/350/12/OR_GLM-L2-LCFA_G19_s20263501200200_e20263501200400_c20263501200424.nc",
            at(2026, 12, 16, 12, 0, 20),
            at(2026, 12, 16, 12, 0, 40),
            at(2026, 12, 16, 12, 0, 42, 400_000),
        ),
        (
            "jpss_sdr",
            "ATMS-SDR/2026/12/16/SATMS_j01_d20261216_t0000083_e0000399_b47027_c20261216002056529000_oebc_ops.h5",
            at(2026, 12, 16, 0, 0, 8, 300_000),
            at(2026, 12, 16, 0, 0, 39, 900_000),
            at(2026, 12, 16, 0, 20, 56, 529_000),
        ),
        (
            "jpss_l2",
            "VIIRS_EFIRE_VIIRSI_EDR/2026/12/16/EFIRE-VIIRSI_v1r3_n20_s202612160000365_e202612160002010_c202612160029125.nc",
            at(2026, 12, 16, 0, 0, 36, 500_000),
            at(2026, 12, 16, 0, 2, 1),
            at(2026, 12, 16, 0, 29, 12, 500_000),
        ),
    ],
)
def test_file_names_give_their_times(names, key, start, end, created):
    found = fetch.granule(names, key)
    assert (found.start, found.end, found.created) == (start, end, created)
    assert fetch.first_key(names, found.stem, start) <= key
    assert fetch.first_key(names, found.stem, start + timedelta(minutes=1)) > key


def test_a_jpss_granule_can_end_after_midnight():
    found = fetch.granule(
        "jpss_sdr",
        "SATMS_j01_d20261216_t2359403_e0000119_b47041_c20261217002056529000_oebc_ops.h5",
    )
    assert found.end == at(2026, 12, 17, 0, 0, 11, 900_000)


def test_other_files_have_no_times():
    assert fetch.granule("goes_r", "GLM-L2-LCFA/2026/350/12/index.html") is None


def test_templates_cover_the_window_once():
    request = Request("listing", each={"sat": ("18", "19")})
    since, until = at(2026, 12, 16, 22, 30), at(2026, 12, 17, 0, 10)

    def texts(template):
        return [text for text, _ in fetch.expand(template, request, since, until)]

    assert texts("{day:%Y/%j}/{hour:%H}/") == [
        "2026/350/22/",
        "2026/350/23/",
        "2026/351/00/",
    ]
    assert texts("{day:%Y/%m/%d}/") == ["2026/12/16/", "2026/12/17/"]
    assert texts("G{sat}/{day:%d}") == ["G18/16", "G18/17", "G19/16", "G19/17"]
    assert texts("from={since}&to={until:%H%M}") == [
        "from=2026-12-16T22:30:00Z&to=0010"
    ]
    assert texts("fixed") == ["fixed"]


def dataset(where=(), **columns):
    base = {"time": Column(("time",)), "platform": Column(const="GOES-19")}
    return Dataset(
        id="demo/rows",
        title="Rows",
        frame="space",
        key=("time",),
        primary="value",
        columns=base | columns,
        where=where,
    )


def decode(format, payload, decl, items=None, fixed=None):
    request = Request(format, items=items, set=fixed or {})
    table = fetch.read(request, payload, decl)
    columns, excluded = fetch.select(decl, table, fixed or {})
    return {name: values.tolist() for name, values in columns.items()}, excluded


def test_csv_rows_are_joined_and_filtered():
    decl = dataset(
        where=(("confidence", "!=", "low"), ("frp", ">=", 2)),
        time=Column(("day", "clock")),
        value=Column(("frp",), units="MW"),
    )
    payload = (
        "﻿day,clock,frp,confidence\n"
        "2026-12-16,0005,10.5,nominal\n"
        "2026-12-16,0006,11,low\n"
        "2026-12-16,0007,1.5,high\n"
        "2026-12-16,0008,,high\n"
    ).encode()
    columns, excluded = decode("csv", payload, decl)
    assert columns == {"time": ["2026-12-160005"], "value": ["10.5"]}
    assert excluded == 3


def test_geojson_fields_are_dotted_paths():
    decl = dataset(
        where=(("properties.type", "in", ["earthquake", "explosion"]),),
        time=Column(("properties.time",), format="ms"),
        value=Column(("properties.mag",), units="1"),
        lon=Column(("geometry.coordinates.0",)),
        event=Column(("id",)),
    )
    payload = b"""{"type": "FeatureCollection", "features": [
        {"id": "a", "properties": {"time": 5, "mag": null, "type": "earthquake"},
         "geometry": {"coordinates": [10.5, 2, 33]}},
        {"id": "b", "properties": {"time": 6, "mag": 4.1, "type": "ice quake"},
         "geometry": null}]}"""
    columns, excluded = decode("geojson", payload, decl)
    assert columns == {"time": [5], "value": [None], "lon": [10.5], "event": ["a"]}
    assert excluded == 1


def test_json_rows_are_found_under_items():
    decl = dataset(value=Column(("value",), units="1"))
    payload = b'{"data": {"rows": [{"time": "x", "value": 1}]}}'
    assert decode("json", payload, decl, "data.rows")[0] == {
        "time": ["x"],
        "value": [1],
    }
    with pytest.raises(ValueError, match="items = 'data.row' is not in the feed"):
        decode("json", payload, decl, "data.row")
    with pytest.raises(TypeError, match="Set items"):
        decode("json", payload, decl)


def test_text_tables_split_on_bars_or_spaces():
    decl = dataset(value=Column(("Latitude",), units="1"), time=Column(("Start",)))
    bars = b"#Network | Latitude | SiteName | Start\nIU|64.87|College, AK|1998\n"
    spaces = b"# Latitude Start\n# deg  yr\n  64.87   1998\n"
    expected = {"time": ["1998"], "value": ["64.87"]}
    assert decode("text", bars, decl)[0] == expected
    assert decode("text", spaces, decl)[0] == expected


def test_fixed_values_fill_fields_the_rows_lack():
    decl = dataset(
        platform=Column(("platform",)),
        value=Column(("value",), units="1"),
    )
    payload = b"time,value\nx,1\ny,2\n"
    columns, _ = decode("csv", payload, decl, fixed={"platform": "GOES-18"})
    assert columns["platform"] == ["GOES-18", "GOES-18"]


def test_a_renamed_field_is_reported_with_the_nearest_name():
    decl = dataset(value=Column(("flux",), units="1"))
    with pytest.raises(ValueError, match="no field 'flux', did you mean 'fluxx'"):
        decode("csv", b"time,fluxx\nx,1\n", decl)


@pytest.mark.parametrize(
    ("format", "payload"),
    [
        ("csv", b"time,value\n"),
        ("json", b"[]"),
        ("geojson", b'{"features": []}'),
        ("text", b"#time | value\n"),
    ],
)
def test_an_empty_feed_has_no_rows(format, payload):
    decl = dataset(value=Column(("value",), units="1"))
    assert decode(format, payload, decl) == ({"time": [], "value": []}, 0)


@pytest.mark.parametrize(
    ("format", "payload", "problem"),
    [
        ("csv", b"", "the body is empty"),
        ("text", b"\n", "the body is empty"),
        ("json", b"", "the body is empty"),
        ("csv", b"<html><body>Down for maintenance</body></html>", "no field 'time'"),
        ("text", b"Service unavailable", "no field 'time'"),
        ("csv", b"time,val\n", "no field 'value', did you mean 'val'"),
    ],
)
def test_an_error_page_is_not_an_empty_feed(format, payload, problem):
    decl = dataset(value=Column(("value",), units="1"))
    with pytest.raises(ValueError, match=problem):
        decode(format, payload, decl)


def test_a_damaged_table_row_is_named():
    decl = dataset(value=Column(("value",), units="1"))
    with pytest.raises(ValueError, match="row 2 has 1 fields"):
        decode("csv", b"time,value\nx,1\ny\n", decl)


def test_arrays_from_an_adapter_keep_their_type():
    decl = dataset(where=(("value", ">", 1),), value=Column(("value",), units="1"))
    times = np.array(["2026-12-16", "2026-12-17"], dtype="M8[us]")
    columns, excluded = fetch.select(
        decl, {"time": times, "value": np.array([1.0, 2.0])}, {}
    )
    assert columns["time"].dtype == "M8[us]"
    assert (columns["value"].tolist(), excluded) == ([2.0], 1)
    with pytest.raises(ValueError, match="differ in length"):
        fetch.select(decl, {"time": times, "value": np.array([1.0])}, {})


def test_the_timeout_covers_the_whole_exchange(feed, tmp_path):
    def trickle(handler):
        # Each byte comes well within the timeout of a socket.
        handler.wfile.write(b"HTTP/1.1 200 OK\r\n")
        for _ in range(40):
            handler.wfile.write(b"X-Wait: 1\r\n")
            handler.wfile.flush()
            time.sleep(0.1)

    feed.answers["feed.example.gov/data.json"] = trickle
    slow = fetch.Client(HOSTS, tmp_path, budget=1000, timeout=timedelta(seconds=0.5))
    started = time.monotonic()
    with pytest.raises(fetch.FetchError, match="took longer than"):
        slow.get(URL)
    slow.close()
    assert time.monotonic() - started < 2


def test_a_request_without_an_answer_is_recorded(feed, client):
    feed.answers["feed.example.gov/data.json"] = lambda handler: None
    with pytest.raises(fetch.FetchError):
        client.get(URL)
    assert client.requests == [(URL, None)]


def test_a_redirect_that_charges_is_refused(feed, client):
    charge = {"Location": "/free.json", "x-amz-request-charged": "requester"}
    feed.answers["feed.example.gov/data.json"] = (302, b"", charge)
    feed.answers["feed.example.gov/free.json"] = (200, b"[]")
    with pytest.raises(fetch.Blocked, match="charges for requests"):
        client.get(URL)
    assert len(feed.asked) == 1
