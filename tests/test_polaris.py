"""Exercise Polaris registration and read-only notebook access without a server."""

import json
from io import BytesIO
from urllib.error import HTTPError

import icechunk as ic
import pytest
import xarray as xr

from constellation_insights.publishing import jobs
from constellation_insights.storage import polaris
from constellation_insights.storage.store import SAMPLES, Atlas


def test_polaris_vends_scoped_access_for_publication_and_pinned_reads(
    monkeypatch, tmp_path
):
    for key, value in {
        "CONSTELLATION_INSIGHTS_STORAGE": "polaris",
        "CONSTELLATION_INSIGHTS_PREFIX": "ci",
        "CONSTELLATION_INSIGHTS_STORE": str(tmp_path / "unused"),
        "POLARIS_URL": "https://catalog",
        "POLARIS_REALM": "test",
        "POLARIS_CLIENT_ID": "client",
        "POLARIS_CLIENT_SECRET": "secret",
        "CATALOG": "warehouse",
        "NAMESPACE": "demo",
        "S3_BUCKET": "test",
        "S3_ENDPOINT": "http://rustfs:9000",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_SNAPSHOT", raising=False)
    calls = []
    registration = {}
    storage = ic.in_memory_storage()

    def serve(request, timeout):
        path = request.selector
        if path.endswith("/oauth/tokens"):
            return BytesIO(b'{"access_token":"access"}')
        assert request.get_header("Authorization") == "Bearer access"
        assert (
            request.get_header("Polaris-icechunk-repository-access-delegation")
            == "vended-credentials"
        )
        calls.append((request.get_method(), path))
        if request.get_method() == "POST":
            registration.update(json.loads(request.data))
        if not registration:
            raise HTTPError(request.full_url, 404, "absent", {}, None)
        config = {
            "client.region": "test",
            "s3.access-key-id": "scoped",
            "s3.secret-access-key": "temporary",
            "s3.session-token": "token",
            "s3.session-token-expires-at-ms": "2000000000000",
        }
        return BytesIO(
            json.dumps(
                {
                    "repository": registration,
                    "storage-access-configs": [{"config": config}],
                }
            ).encode()
        )

    grants = []

    def s3(**kwargs):
        assert kwargs["prefix"] == "demo/ci_atlas/"
        assert kwargs["endpoint_url"] == "http://rustfs:9000"
        assert kwargs["force_path_style"] and kwargs["allow_http"]
        grants.append(kwargs["get_credentials"])
        assert grants[-1]().access_key_id == "scoped"
        return storage

    monkeypatch.setattr(polaris, "urlopen", serve)
    monkeypatch.setattr(ic, "s3_storage", s3)
    with pytest.raises(LookupError, match="publication"):
        Atlas()
    assert len(calls) == 1 and calls[0][0] == "GET"
    result = jobs.refresh(source=SAMPLES)
    assert registration == {"name": "ci_atlas", "location": "s3://test/demo/ci_atlas/"}
    assert calls[1][1].endswith("ci_atlas?access-mode=read-write")
    reader = Atlas(workers=4)
    assert reader.snapshot == result["snapshot"]
    groups = ["orbits", "observations/lightning", "observations/weather"]
    loaded = reader.read_many(groups)
    serial = Atlas(snapshot=reader.snapshot, workers=1)
    for name, dataset in loaded.items():
        xr.testing.assert_identical(dataset, serial.read(name))
    loaded[groups[1]].value.values[:] = -1
    xr.testing.assert_identical(reader.study("lightning"), serial.study("lightning"))
    grants[-1]()  # refresh STS credentials for a long-lived reader
    assert all(
        method == "GET" and path.endswith("?access-mode=read")
        for method, path in calls[3:]
    )
    assert not (tmp_path / "unused").exists()
