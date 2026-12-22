"""Copy paused Icechunk registrations between buckets on one RustFS endpoint.

Run from the dataviz checkout with S3_ENDPOINT and AWS credentials set:

    uv run --locked --with 'boto3>=1.37' python scripts/catalog/copy_repositories.py \
        source.json destination.json --writers-paused [--verify-only]

Each manifest contains registrations with name and location. Registration IDs
are catalog-specific and optional. Provision the destination bucket separately.
Keep writers and maintenance stopped on both sides until verification completes.
This command never edits a registration or removes an object.
"""

import argparse
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import SpooledTemporaryFile

import icechunk as ic


@dataclass(frozen=True)
class Location:
    bucket: str
    prefix: str


def _locations(manifest):
    locations = {}
    for row in manifest["registrations"]:
        name = row["name"]
        match = re.fullmatch(
            r"s3://([a-z0-9][a-z0-9.-]+[a-z0-9])/([\w.+=-]+(?:/[\w.+=-]+)*)/?",
            row["location"],
            re.ASCII,
        )
        if not match or {".", ".."}.intersection(match[2].split("/")):
            raise ValueError(f"Invalid S3 repository location for {name}")
        location = Location(match[1], match[2] + "/")
        if name in locations or any(
            other.bucket == location.bucket
            and (
                other.prefix.startswith(location.prefix)
                or location.prefix.startswith(other.prefix)
            )
            for other in locations.values()
        ):
            raise ValueError(f"Duplicate name or overlapping location for {name}")
        locations[name] = location

    prefixes = [
        name.removesuffix("_atlas") for name in locations if name.endswith("_atlas")
    ]
    if len(prefixes) != 1 or not re.fullmatch("[a-z][a-z0-9_]*", prefixes[0]):
        raise ValueError("Expected one prefixed atlas registration")
    prefix = prefixes[0]
    sources = Path(__file__).resolve().parents[2].glob("sources/*/source.toml")
    expected = {
        f"{prefix}_atlas",
        f"{prefix}_runs",
        f"{prefix}_state",
        *(f"{prefix}_source_{path.parent.name}" for path in sources),
    }
    if len(expected) != 19 or locations.keys() != expected:
        raise ValueError("Require the atlas, all 16 declared sources, runs and state")
    return locations


def _inventory(s3, location):
    objects = {}
    pages = s3.get_paginator("list_objects_v2").paginate(
        Bucket=location.bucket, Prefix=location.prefix
    )
    for page in pages:
        for item in page.get("Contents", []):
            key = item["Key"]
            relative = key.removeprefix(location.prefix)
            if (
                relative == key
                or relative in objects
                or {".", ".."}.intersection(relative.split("/"))
            ):
                raise ValueError("Invalid or duplicate object in S3 listing")
            objects[relative] = (item["Size"], item["ETag"])
    return objects


def _history(s3, location):
    # The operator can supply a client with credentials different from the
    # environment. Use that same identity for Icechunk's read-only validation.
    credentials = s3._request_signer._credentials.get_frozen_credentials()
    storage = ic.s3_storage(
        bucket=location.bucket,
        prefix=location.prefix,
        region=s3.meta.region_name,
        endpoint_url=s3.meta.endpoint_url,
        allow_http=s3.meta.endpoint_url.startswith("http://"),
        force_path_style=True,
        access_key_id=credentials.access_key,
        secret_access_key=credentials.secret_key,
        session_token=credentials.token,
    )
    repo = ic.Repository.open(storage)
    branches = {name: repo.lookup_branch(name) for name in sorted(repo.list_branches())}
    tags = {name: repo.lookup_tag(name) for name in sorted(repo.list_tags())}
    if "main" not in branches:
        raise ValueError("Missing Icechunk main branch")
    snapshots = {}
    for head in set(branches.values()) | set(tags.values()):
        repo.readonly_session(snapshot_id=head)
        if head not in snapshots:
            for snapshot in repo.ancestry(snapshot_id=head):
                snapshots[snapshot.id] = snapshot.parent_id
        if head not in snapshots:
            raise ValueError("Missing Icechunk ancestry for a branch or tag")
    return branches, tags, snapshots


def _read(s3, location, key, version, spool=None):
    size, etag = version
    response = s3.get_object(
        Bucket=location.bucket, Key=location.prefix + key, IfMatch=etag
    )
    digest = sha256()
    count = 0
    with closing(response["Body"]) as body:
        while block := body.read(1024 * 1024):
            digest.update(block)
            count += len(block)
            if spool is not None:
                spool.write(block)
    if count != size:
        raise ValueError(f"Incomplete object read for {key}")
    headers = {
        field: response[field]
        for field in ("Metadata", "ContentType", "ContentEncoding", "CacheControl")
        if field in response
    }
    return digest.digest(), headers


@dataclass
class Plan:
    name: str
    source: Location
    destination: Location
    original: dict
    existing: dict
    history: tuple

    def check(self, s3, key):
        source = _read(s3, self.source, key, self.original[key])
        if source != _read(s3, self.destination, key, self.existing[key]):
            raise ValueError(f"Conflicting destination object in {self.name}/{key}")

    def copy(self, s3, key):
        with SpooledTemporaryFile(max_size=8 * 1024 * 1024) as spool:
            digest, headers = _read(s3, self.source, key, self.original[key], spool)
            spool.seek(0)
            # CopyObject conditions apply to the source on older S3 servers.
            # A conditional PutObject protects even against a concurrent create.
            result = s3.put_object(
                Bucket=self.destination.bucket,
                Key=self.destination.prefix + key,
                Body=spool,
                IfNoneMatch="*",
                **headers,
            )
        # Multipart ETags can change when storing the copy in one part.
        # Pin reads to the new ETag and compare the actual bytes and metadata.
        version = (self.original[key][0], result["ETag"])
        if (digest, headers) != _read(s3, self.destination, key, version):
            raise ValueError(f"Corrupt destination copy in {self.name}/{key}")
        return key, version


def _prepare(s3, name, source, destination, verify_only, workers):
    original = _inventory(s3, source)
    existing = _inventory(s3, destination)
    if not original:
        raise ValueError(f"Empty source registration for {name}")
    if existing.keys() - original.keys():
        raise ValueError(f"Unexpected destination objects in {name}")
    if verify_only and original.keys() != existing.keys():
        raise ValueError(f"Incomplete destination for {name}")
    history = _history(s3, source)
    if any(f"snapshots/{pin}" not in original for pin in history[2]):
        raise ValueError(f"Missing source snapshot object in {name}")
    plan = Plan(name, source, destination, original, existing, history)
    list(workers.map(lambda key: plan.check(s3, key), existing, buffersize=16))
    return plan


def _transfer(s3, plan, workers):
    missing = plan.original.keys() - plan.existing.keys()
    # Leave the pointers until last so a partial transfer can be resumed.
    refs = {key for key in missing if key == "repo" or key.startswith("refs/")}
    for keys in (missing - refs, refs):
        plan.existing.update(
            workers.map(lambda key: plan.copy(s3, key), keys, buffersize=16)
        )

    branches, tags, snapshots = plan.history
    return {
        "objects": len(plan.original),
        "bytes": sum(size for size, _ in plan.original.values()),
        "copied": len(missing),
        "snapshots": len(snapshots),
        "branches": branches,
        "tags": tags,
    }


def copy_repositories(
    source, destination, s3, *, writers_paused: bool, verify_only=False
):
    """Verify and optionally complete an additive copy of all 19 repositories."""
    if writers_paused is not True:
        raise ValueError("Pause all writers and maintenance before copying")
    sources, targets = _locations(source), _locations(destination)
    buckets = {location.bucket for location in targets.values()}
    if sources.keys() != targets.keys():
        raise ValueError("Source and destination registration names differ")
    if len(buckets) != 1 or any(loc.bucket in buckets for loc in sources.values()):
        raise ValueError("Use one destination bucket separate from every source bucket")
    # Catch conflicts anywhere in a resume before adding any further objects.
    with ThreadPoolExecutor(max_workers=8) as workers:
        plans = [
            _prepare(s3, name, sources[name], targets[name], verify_only, workers)
            for name in sorted(sources)
        ]
        reports = {plan.name: _transfer(s3, plan, workers) for plan in plans}
    # Reopen both sides after the entire transfer, including any repositories
    # that finished early or were already complete when the copy resumed.
    for plan in plans:
        if _inventory(s3, plan.destination) != plan.existing:
            raise ValueError(f"Destination changed during copy of {plan.name}")
        if _history(s3, plan.destination) != plan.history:
            raise ValueError(f"Icechunk history mismatch for {plan.name}")
        if (
            _inventory(s3, plan.source) != plan.original
            or _history(s3, plan.source) != plan.history
        ):
            raise ValueError(f"Source changed during copy of {plan.name}")
    return {
        "bucket": next(iter(buckets)),
        "repositories": reports,
        **{
            field: sum(report[field] for report in reports.values())
            for field in ("objects", "bytes", "copied")
        },
    }


def main():
    import boto3
    from botocore.config import Config

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--writers-paused", action="store_true", required=True)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    s3 = boto3.client(
        "s3",
        endpoint_url=os.environ["S3_ENDPOINT"],
        region_name=os.environ.get("AWS_DEFAULT_REGION", "us-east-1"),
        config=Config(s3={"addressing_style": "path"}),
    )
    report = copy_repositories(
        json.loads(args.source.read_text()),
        json.loads(args.destination.read_text()),
        s3,
        writers_paused=args.writers_paused,
        verify_only=args.verify_only,
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
