"""Open the named S3 buckets and folders that storage.toml lists.

A study's data.py asks for a location by name and decides what to read there. Nothing
here knows what a location holds, and nothing here can write to one.
"""

import io
import os
import re
import tomllib
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from constellation_insights._paths import project_root

FILE = "storage.toml"
KEYS = {"path", "url", "region", "endpoint", "credentials"}
BLOCK = 1 << 20  # HDF5 asks for many small pieces that lie close together


@dataclass(frozen=True)
class Location:
    """A folder or an S3 prefix. Paths inside it are relative and use "/"."""

    name: str
    folder: Path | None = None
    bucket: str = ""
    prefix: str = ""
    region: str | None = None
    endpoint: str | None = None
    credentials: str = "anonymous"

    def files(self, prefix="", match="*") -> list[str]:
        """The files below ``prefix`` whose name fits ``match``, in order of path.

        Name the narrowest prefix you can. Everything below it is listed.
        """
        prefix = _inside(prefix) if prefix else ""
        if self.folder is None:
            start = "/".join(filter(None, (self.prefix, prefix)))
            cut = len(self.prefix) + 1 if self.prefix else 0
            found = [
                item["path"][cut:]
                for batch in self._store().list(start or None)
                for item in batch
            ]
        else:
            top = self._folder() / prefix
            found = [
                (Path(folder) / name).relative_to(self.folder).as_posix()
                for folder, _, names in os.walk(top, onerror=_raise)
                for name in names
            ]
        return sorted(p for p in found if fnmatch(PurePosixPath(p).name, match))

    def open(self, path):
        """Open one file for reading. Only the parts that are read are transferred."""
        path = _inside(path)
        if self.folder is not None:
            return (self._folder() / path).open("rb")
        key = "/".join(filter(None, (self.prefix, path)))
        return io.BufferedReader(_Object(self._store(), key), BLOCK)

    def hdf5(self, path):
        """Open an HDF5 file. Use it in ``with``, and read only the rows you need."""
        import h5py

        if self.folder is not None:
            # Many NFS servers have no lock service, and nothing is written here.
            return h5py.File(self._folder() / _inside(path), "r", locking=False)
        return h5py.File(self.open(path), "r")

    def icechunk(self, prefix=""):
        """Open an existing Icechunk repository."""
        import icechunk as ic

        prefix = _inside(prefix) if prefix else ""
        if self.folder is not None:
            storage = ic.local_filesystem_storage(str(self._folder() / prefix))
        else:
            storage = ic.s3_storage(
                bucket=self.bucket,
                prefix="/".join(filter(None, (self.prefix, prefix))),
                region=self.region,
                endpoint_url=self.endpoint,
                allow_http=(self.endpoint or "").startswith("http://"),
                force_path_style=self.endpoint is not None,
                anonymous=self.credentials == "anonymous" or None,
                from_env=self.credentials == "default" or None,
                **self._keys(),
            )
        return ic.Repository.open(storage)

    def _folder(self):
        if not self.folder.is_dir():
            raise FileNotFoundError(
                f"{self.name}: {self.folder} does not exist here. If it is a network "
                "share, mount it on this computer or in this container."
            )
        return self.folder

    def _keys(self):
        """Read the keys from the environment when they are used, never from a file."""
        prefix = self.credentials.removeprefix("env:")
        if prefix == self.credentials:
            return {}
        names = {
            "access_key_id": f"{prefix}_ACCESS_KEY_ID",
            "secret_access_key": f"{prefix}_SECRET_ACCESS_KEY",
        }
        if missing := [name for name in names.values() if not os.getenv(name)]:
            raise LookupError(f"{self.name}: set {' and '.join(missing)}")
        keys = {field: os.environ[name] for field, name in names.items()}
        if token := os.getenv(f"{prefix}_SESSION_TOKEN"):
            keys["session_token"] = token
        return keys

    def _store(self):
        from obstore.store import S3Store

        options = {"region": self.region, "endpoint": self.endpoint, **self._keys()}
        options = {key: value for key, value in options.items() if value}
        if self.credentials == "anonymous":
            options["skip_signature"] = True
        if (self.endpoint or "").startswith("http://"):
            options["client_options"] = {"allow_http": True}
        return S3Store(self.bucket, **options)


class _Object(io.RawIOBase):
    """One S3 object as a file that can seek, for readers such as h5py."""

    def __init__(self, store, key):
        self._store, self._key = store, key
        self._size, self._at = store.head(key)["size"], 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self._at

    def seek(self, offset, whence=io.SEEK_SET):
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self._at, io.SEEK_END: self._size}[whence]
        if base + offset < 0:
            raise ValueError("Cannot seek before the start of the file")
        self._at = base + offset
        return self._at

    def readinto(self, buffer):
        size = min(len(buffer), self._size - self._at)
        if size <= 0:
            return 0
        part = self._store.get_range(self._key, start=self._at, length=size)
        buffer[: len(part)] = memoryview(part)
        self._at += len(part)
        return len(part)


def location(name: str, root: Path | None = None) -> Location:
    """The location that storage.toml calls ``name``.

    ``CONSTELLATION_INSIGHTS_LOCATION_<NAME>`` replaces a folder on one computer, for
    example where a container mounts a share somewhere else.
    """
    root = root or project_root()
    found, problems = load_locations(root)
    if problems:
        raise ValueError("\n".join(problems))
    if name not in found:
        known = ", ".join(found) or "none"
        raise LookupError(f"{root / FILE} has no location {name!r}. It lists {known}.")
    return found[name]


def load_locations(root: Path) -> tuple[dict[str, Location], list[str]]:
    """Read every location and list all problems. Nothing is opened."""
    file = root / FILE
    if not file.is_file():
        return {}, []
    try:
        table = tomllib.loads(file.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        return {}, [f"{file}: {exc}"]
    found, problems = {}, []
    for name, entry in table.items():
        try:
            found[name] = _location(name, entry, root)
        except ValueError as exc:
            problems.append(f"{file}: {name}: {exc}")
    return found, problems


def _location(name, entry, root):
    if not re.fullmatch("[a-z][a-z0-9_]*", name):
        raise ValueError("use lowercase letters, digits and _")
    if not isinstance(entry, dict):
        raise ValueError("must be a table")  # noqa: TRY004
    if unknown := entry.keys() - KEYS:
        raise ValueError(
            f"unknown {', '.join(sorted(unknown))}. Keys and passwords never go in "
            'this file. Name their variables with credentials = "env:<PREFIX>".'
        )
    if not all(isinstance(value, str) and value for value in entry.values()):
        raise ValueError("every value must be text")
    if ("path" in entry) == ("url" in entry):
        raise ValueError("needs either path, for a folder, or url, for S3")
    if "path" in entry:
        if len(entry) > 1:
            raise ValueError("a folder takes only path")
        chosen = os.getenv(f"CONSTELLATION_INSIGHTS_LOCATION_{name.upper()}")
        return Location(name, folder=root / Path(chosen or entry["path"]).expanduser())
    url = urlsplit(entry["url"])
    if url.scheme != "s3" or not url.netloc or "@" in url.netloc:
        raise ValueError("url must look like s3://bucket/prefix")
    credentials = entry.get("credentials", "")
    if not re.fullmatch("anonymous|default|env:[A-Z][A-Z0-9_]*", credentials):
        raise ValueError(
            'credentials must be "anonymous", "default" for the usual AWS settings, '
            'or "env:<PREFIX>"'
        )
    endpoint = entry.get("endpoint")
    if endpoint and urlsplit(endpoint).scheme not in ("http", "https"):
        raise ValueError("endpoint must start with https:// or http://")
    return Location(
        name,
        bucket=url.netloc,
        prefix=url.path.strip("/"),
        region=entry.get("region"),
        endpoint=endpoint,
        credentials=credentials,
    )


def _inside(path):
    parts = PurePosixPath(path)
    if parts.is_absolute() or ".." in parts.parts or not parts.parts:
        raise ValueError(f"{path!r} must be a path inside the location")
    return parts.as_posix()


def _raise(error):
    raise error
