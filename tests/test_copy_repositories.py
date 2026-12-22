"""Exercise a paused migration with real local Icechunk repositories and no HTTP."""

from hashlib import sha256
from io import BytesIO
from itertools import batched
from pathlib import Path
from shutil import copytree
from types import SimpleNamespace

import icechunk as ic
import pytest

from scripts.catalog.copy_repositories import copy_repositories


def manifest(bucket, root):
    names = ["atlas", "runs", "state"] + sorted(
        f"source_{path.parent.name}" for path in Path("sources").glob("*/source.toml")
    )
    return {
        "registrations": [
            {"name": f"ci_{name}", "location": f"s3://{bucket}/{root}/ci_{name}/"}
            for name in names
        ]
    }


class Objects:
    """Expose the test directory as paginated, conditional S3 objects."""

    meta = SimpleNamespace(region_name="us-east-1", endpoint_url="http://test.invalid")
    _request_signer = SimpleNamespace(
        _credentials=SimpleNamespace(
            get_frozen_credentials=lambda: SimpleNamespace(
                access_key="test", secret_key="test", token=None
            )
        )
    )

    def __init__(self, root):
        self.root = root
        self.written = []
        self.headers = {
            "Metadata": {"stamp": "original"},
            "ContentType": "binary/octet-stream",
        }

    def storage(self, *, bucket, prefix, **kwargs):
        assert kwargs["force_path_style"] and kwargs["allow_http"]
        assert kwargs["endpoint_url"] == self.meta.endpoint_url
        return ic.local_filesystem_storage(str(self.root / bucket / prefix))

    def get_paginator(self, operation):
        assert operation == "list_objects_v2"
        return self

    def etag(self, path):
        # Multipart source and single-part destination have different ETags.
        return sha256(path.read_bytes() + str(path).encode()).hexdigest()

    def paginate(self, *, Bucket, Prefix):
        root = self.root / Bucket
        files = (f for f in (root / Prefix).rglob("*") if f.is_file())
        for page in batched(files, 2):
            yield {
                "Contents": [
                    {
                        "Key": str(path.relative_to(root)),
                        "Size": path.stat().st_size,
                        "ETag": self.etag(path),
                    }
                    for path in page
                ]
            }
        yield {}

    def get_object(self, *, Bucket, Key, IfMatch):
        path = self.root / Bucket / Key
        assert self.etag(path) == IfMatch
        return {"Body": BytesIO(path.read_bytes()), **self.headers}

    def put_object(self, *, Bucket, Key, Body, IfNoneMatch, **headers):
        assert Bucket == "dedicated" and Key.startswith(
            "earth-observations/noaa/goes-r/"
        )
        assert IfNoneMatch == "*" and headers == self.headers
        path = self.root / Bucket / Key
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as output:
            output.write(Body.read())
        self.written.append(path)
        return {"ETag": self.etag(path)}


@pytest.fixture
def catalogs():
    source = manifest("shared", "demo")
    source["registrations"][0]["registration_id"] = "opaque-entity"
    destination = manifest("dedicated", "earth-observations/noaa/goes-r")
    destination["registrations"].reverse()
    return source, destination


@pytest.fixture
def objects(tmp_path, monkeypatch, catalogs):
    objects = Objects(tmp_path)
    monkeypatch.setattr(ic, "s3_storage", objects.storage)
    empty = tmp_path / "empty"
    ic.Repository.create(ic.local_filesystem_storage(str(empty)))
    for record in catalogs[0]["registrations"]:
        copytree(empty, tmp_path / "shared/demo" / record["name"])
    atlas = tmp_path / "shared/demo/ci_atlas"
    repo = ic.Repository.open(ic.local_filesystem_storage(str(atlas)))
    pin = repo.writable_session("main").commit("week one", allow_empty=True)
    repo.create_tag("published", pin)
    repo.create_branch("review", pin)
    repo.writable_session("main").commit("week two", allow_empty=True)
    repo.writable_session("review").commit("candidate", allow_empty=True)
    # Unreferenced objects must also be preserved, including archived history.
    (atlas / "retained").write_bytes(b"old")
    return objects


def test_copy_history_resume_and_verify_only(catalogs, objects, monkeypatch):
    original = objects.put_object

    def interrupt(**kwargs):
        if kwargs["Key"].endswith("/repo"):
            raise RuntimeError("interrupted")
        return original(**kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(objects, "put_object", interrupt)
        with pytest.raises(RuntimeError, match="interrupted"):
            copy_repositories(*catalogs, objects, writers_paused=True)
    partial = len(objects.written)
    assert partial and all(path.name != "repo" for path in objects.written)
    with pytest.raises(ValueError, match="Incomplete destination"):
        copy_repositories(*catalogs, objects, writers_paused=True, verify_only=True)
    assert len(objects.written) == partial
    report = copy_repositories(*catalogs, objects, writers_paused=True)
    assert len(report["repositories"]) == 19
    assert report["objects"] == len(objects.written) == partial + report["copied"]
    assert sum(file.stat().st_size for file in objects.written) == report["bytes"]
    assert any(file.name == "retained" for file in objects.written)
    atlas = report["repositories"]["ci_atlas"]
    assert atlas["snapshots"] == 4
    assert atlas["branches"].keys() == {"main", "review"}
    assert atlas["tags"].keys() == {"published"}
    assert atlas["tags"]["published"] not in atlas["branches"].values()
    verified = copy_repositories(
        *catalogs, objects, writers_paused=True, verify_only=True
    )
    assert verified["copied"] == 0 and verified["bytes"] == report["bytes"]
    assert verified["repositories"]["ci_state"]["snapshots"] == 1


def test_preflight_rejects_conflicts_anywhere_before_writing(catalogs, objects):
    path = objects.root / "dedicated/earth-observations/noaa/goes-r/ci_state"
    path.mkdir(parents=True)
    (path / "unexpected").write_bytes(b"unexpected")
    with pytest.raises(ValueError, match="Unexpected destination"):
        copy_repositories(*catalogs, objects, writers_paused=True)
    (path / "unexpected").unlink()
    original = (objects.root / "shared/demo/ci_state/repo").read_bytes()
    conflict = original[::-1]
    (path / "repo").write_bytes(conflict)
    with pytest.raises(ValueError, match="Conflicting destination"):
        copy_repositories(*catalogs, objects, writers_paused=True)
    assert not objects.written and (path / "repo").read_bytes() == conflict


@pytest.mark.parametrize(
    ("failure", "message"),
    [("corruption", "Corrupt destination"), ("mutation", "Source changed")],
)
def test_read_back_and_relist_source(catalogs, objects, monkeypatch, failure, message):
    put = objects.put_object

    def changed(**kwargs):
        if kwargs["Key"].endswith("/retained"):
            if failure == "corruption":
                kwargs["Body"] = BytesIO(b"bad")
            else:
                (objects.root / "shared/demo/ci_atlas/new").write_bytes(b"new")
        return put(**kwargs)

    monkeypatch.setattr(objects, "put_object", changed)
    with pytest.raises(ValueError, match=message):
        copy_repositories(*catalogs, objects, writers_paused=True)


def test_wrong_icechunk_history(catalogs, objects, monkeypatch):
    def storage(**kwargs):
        if kwargs["bucket"] == "dedicated":
            return ic.local_filesystem_storage(str(objects.root / "empty"))
        return objects.storage(**kwargs)

    monkeypatch.setattr(ic, "s3_storage", storage)
    with pytest.raises(ValueError, match="Icechunk history mismatch"):
        copy_repositories(*catalogs, objects, writers_paused=True)


def test_create_race_cannot_clobber_an_object(catalogs, objects, monkeypatch):
    put = objects.put_object
    target = objects.root / "dedicated/earth-observations/noaa/goes-r/ci_atlas/repo"

    def concurrent_create(**kwargs):
        if kwargs["Key"].endswith("/ci_atlas/repo"):
            target.write_bytes(b"another writer")
        return put(**kwargs)

    monkeypatch.setattr(objects, "put_object", concurrent_create)
    with pytest.raises(FileExistsError):
        copy_repositories(*catalogs, objects, writers_paused=True)
    assert target.read_bytes() == b"another writer"


def test_detects_late_destination_changes(catalogs, objects, monkeypatch):
    put = objects.put_object
    target = objects.root / "dedicated/earth-observations/noaa/goes-r/ci_atlas/repo"

    def concurrent_change(**kwargs):
        if kwargs["Key"].endswith("/ci_state/repo"):
            target.write_bytes(b"changed after earlier repository completed")
        return put(**kwargs)

    monkeypatch.setattr(objects, "put_object", concurrent_change)
    with pytest.raises(ValueError, match="Destination changed"):
        copy_repositories(*catalogs, objects, writers_paused=True)


def test_different_prefix_in_the_same_bucket_is_not_a_migration(catalogs):
    with pytest.raises(ValueError, match="separate"):
        copy_repositories(
            catalogs[0], manifest("shared", "new"), None, writers_paused=True
        )


@pytest.mark.parametrize(
    "location",
    [
        "s3://shared/new/",
        "s3://third/another/",
        "s3://dedicated/",
        "s3://dedicated/p/../ci_state/",
        "s3://dedicated/earth-observations/noaa/goes-r/ci_atlas/child/",
        "s3://dedicated/different///path/",
        "https://other/unrelated",
    ],
)
def test_unsafe_location_rejected_before_s3(catalogs, location):
    catalogs[1]["registrations"][0]["location"] = location
    with pytest.raises(ValueError):
        copy_repositories(*catalogs, None, writers_paused=True)


def test_requires_explicit_pause_and_complete_inventory(catalogs):
    with pytest.raises(ValueError, match="Pause"):
        copy_repositories(*catalogs, None, writers_paused=False)
    catalogs[0]["registrations"].pop()
    with pytest.raises(ValueError, match="16 declared"):
        copy_repositories(*catalogs, None, writers_paused=True)
