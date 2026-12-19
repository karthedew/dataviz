"""Run a source's adapter in its own environment, away from the network.

An adapter may need extra packages such as a NetCDF reader. It gets files that
are already on disk and returns arrays. Constellation Insights calls `decode`.
`uv` then runs this same file in an environment with NumPy and the adapter's
declared dependencies, so this module must work without `constellation_insights`.

The result of each file is written as soon as it is decoded. A file that crashes or
hangs the process therefore costs only itself, and a new process goes on after it.
"""

import importlib.util
import json
import math
import os
import re
import signal
import subprocess
import sys
import tomllib
import traceback
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np

# One launcher for each set of dependencies. uv keeps an environment per path, so
# this stays in the checkout rather than in a lake or a temporary folder.
LAUNCHERS = Path(
    os.getenv(
        "CONSTELLATION_INSIGHTS_ADAPTERS",
        Path(__file__).resolve().parents[2] / ".local/adapters",
    )
)
INSTALL_TIMEOUT = timedelta(minutes=10)
# Files that may end the process in one call. The ones after them wait, so that a
# broken adapter does not take the timeout of every file.
CRASHES = 3
# How uv reports that its child was ended by the alarm set in `_main`.
TIMED_OUT = 128 + signal.SIGALRM
_HEADER = re.compile(r"(?m)^# /// script\s*$\n((?:#.*\n)+?)# ///\s*$")


class AdapterError(RuntimeError):
    """The adapter could not be started, or gave back something unusable."""


@dataclass(frozen=True)
class Decoded:
    tables: dict[str, dict[str, np.ndarray]]
    follow: list[dict]  # what to download next: {"url": ..., "set": {...}}
    error: str | None


def decode(
    adapter: Path,
    files: list[tuple[Path, dict]],
    folder: Path,
    *,
    parameters: dict,
    context: dict[str, dict[str, np.ndarray]],
    timeout: timedelta,
) -> list[Decoded | None]:
    """Decode files in their order. `folder` must be private and empty.

    Each file comes with its `meta`: url, object, set, start, end and created, plus
    received and bytes for an object from a bucket. `timeout` is for one file. None
    stands for a file that was not tried, because several before it crashed.
    """
    home = folder / "home"
    home.mkdir()
    # Nothing else is passed on, so no credential of the user reaches an adapter.
    environment = {
        "PATH": os.environ["PATH"],
        "TMPDIR": str(folder),
        "UV_CACHE_DIR": os.environ.get("UV_CACHE_DIR", str(Path.home() / ".cache/uv")),
        "HOME": str(home),
    }
    launcher = _launcher(adapter)
    _prepare(launcher, adapter, environment)

    for i, columns in enumerate(context.values()):
        _save(folder / f"context{i}.npz", columns)
    job = {
        "adapter": str(adapter),
        "folder": str(folder),
        "parameters": parameters,
        "context": list(context),
        "files": [{"path": str(path), "meta": meta} for path, meta in files],
    }
    command = ["run", "--no-config", "--python", sys.executable, "--script"]
    results, crashes = [], 0
    while len(results) < len(files) and crashes < CRASHES:
        job |= {"first": len(results), "timeout": math.ceil(timeout.total_seconds())}
        status, output = _uv(
            [*command, str(launcher)],
            environment | {"UV_OFFLINE": "1"},
            # The process keeps to the timeout by itself. This is for uv.
            timeout * (len(files) + 1),
            input=json.dumps(job, default=datetime.isoformat),
        )
        while (
            len(results) < len(files)
            and (outcome := folder / f"outcome{len(results)}.json").exists()
        ):
            results.append(
                _result(folder, len(results), json.loads(outcome.read_text()))
            )
        if len(results) == len(files):
            break
        problem = f"ended with exit status {status}: {output.strip()[-1500:]}"
        if status == TIMED_OUT:
            problem = f"took longer than {timeout}"
        if not (folder / f"began{len(results)}").exists():
            raise AdapterError(f"{_named(adapter)} could not run, it {problem}")
        results.append(Decoded({}, [], f"the decoder {problem}"))
        crashes += 1
    return results + [None] * (len(files) - len(results))


def _result(folder, i, outcome):
    tables = {name: {} for name in outcome["tables"]}
    if not outcome["error"]:
        with np.load(folder / f"tables{i}.npz", allow_pickle=False) as arrays:
            for key in arrays:
                dataset, _, column = key.partition("/")
                tables[dataset][column] = arrays[key]
    return Decoded(tables, outcome["follow"], outcome["error"])


def _launcher(adapter):
    """Write a script with the adapter's requirements that runs this file."""
    if not (header := _HEADER.search(adapter.read_text(encoding="utf-8"))):
        raise AdapterError(
            f"{_named(adapter)} has no header. Start it with # /// script, "
            "# requires-python, # dependencies and # ///"
        )
    needs = tomllib.loads(re.sub("(?m)^# ?", "", header[1]))
    lines = [
        f"requires-python = {json.dumps(needs.get('requires-python', '>=3.14'))}",
        f"dependencies = {json.dumps([*needs.get('dependencies', []), 'numpy'])}",
    ]
    text = "\n".join(
        [
            "# /// script",
            *(f"# {line}" for line in lines),
            "# ///",
            "import runpy",
            f"runpy.run_path({str(Path(__file__).resolve())!r}, run_name='__main__')",
            "",
        ]
    )
    name = sha256(f"{sys.executable}\n{text}".encode()).hexdigest()[:16]
    launcher = LAUNCHERS / f"{name}.py"
    if not launcher.exists():
        LAUNCHERS.mkdir(parents=True, exist_ok=True)
        # Sources with the same requirements start at once, in threads of one process.
        with NamedTemporaryFile(
            "w", encoding="utf-8", dir=LAUNCHERS, suffix=".tmp", delete=False
        ) as draft:
            draft.write(text)
        Path(draft.name).replace(launcher)
    return launcher


def _prepare(launcher, adapter, environment):
    """Install what the adapter needs. Only a missing package uses the network."""
    command = ["sync", "--no-config", "--python", sys.executable]
    command += ["--script", str(launcher)]
    for settings in ({"UV_OFFLINE": "1"}, {}):
        status, output = _uv(command, environment | settings, INSTALL_TIMEOUT)
        if not status:
            return
    raise AdapterError(
        f"the packages of {_named(adapter)} could not be installed: "
        f"{output.strip()[-1500:]}"
    )


def _uv(arguments, environment, timeout, input=""):
    """Run uv to its end. Returns its exit status and what it printed."""
    # uv starts Python as its child. In a session of their own both can be killed,
    # and a Ctrl-C meant for the loop does not reach them.
    process = subprocess.Popen(
        ["uv", *arguments],
        env=environment,
        cwd=environment["TMPDIR"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    try:
        output, _ = process.communicate(input, timeout=timeout.total_seconds())
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        raise AdapterError(f"uv {arguments[0]} took longer than {timeout}") from None
    return process.returncode, output


def _named(adapter):
    return f"sources/{adapter.parent.name}/{adapter.name}"


def _save(path, columns):
    with path.open("wb") as file:
        np.savez(file, **{name: _plain(name, v) for name, v in columns.items()})


def _plain(name, values):
    """An array that can be saved without pickling, with its gaps kept as gaps."""
    if isinstance(values, np.ma.MaskedArray):
        # Without this the fill value of a NetCDF file would pass for a reading.
        if np.ma.is_masked(values):
            if values.dtype.kind in "iuf":
                values = values.astype("float64").filled(np.nan)
            else:
                values = values.filled(
                    {"M": np.datetime64("NaT")}.get(values.dtype.kind, "")
                )
        values = np.ma.getdata(values)
    values = np.asarray(values)
    if values.dtype.kind == "S":
        return np.char.decode(values, "utf-8")
    if values.dtype.kind not in "OT":
        return values
    texts = values.tolist()
    if all(text is None or isinstance(text, str) for text in texts):
        return np.array([text or "" for text in texts], dtype="U")
    kinds = sorted({type(value).__name__ for value in texts})
    raise TypeError(
        f"{name} holds Python objects ({', '.join(kinds)}). Return numbers, "
        "datetime64 or text"
    )


# Inside the adapter's environment


def _main():
    job = json.load(sys.stdin)
    # The default action ends the process even inside a C library, and also when the
    # pipeline that started it is gone.
    signal.alarm(job["timeout"])
    sys.addaudithook(_stay_offline)
    folder = Path(job["folder"])
    context = {}
    for i, id in enumerate(job["context"]):
        with np.load(folder / f"context{i}.npz", allow_pickle=False) as arrays:
            context[id] = dict(arrays)
    spec = importlib.util.spec_from_file_location("adapter", job["adapter"])
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    for i, file in enumerate(job["files"][job["first"] :], start=job["first"]):
        signal.alarm(job["timeout"])
        (folder / f"began{i}").touch()
        meta = file["meta"] | {"parameters": job["parameters"], "context": context}
        outcome = json.dumps(_decode(adapter, Path(file["path"]), meta, folder, i))
        draft = folder / f"outcome{i}.tmp"
        draft.write_text(outcome)
        draft.rename(folder / f"outcome{i}.json")


def _decode(adapter, path, meta, folder, i):
    for name in ("start", "end", "created", "received"):
        if meta.get(name):
            meta[name] = datetime.fromisoformat(meta[name])
    try:
        tables = adapter.decode(path, meta)
        columns = {
            f"{dataset}/{name}": values
            for dataset, table in tables.items()
            for name, values in table.items()
        }
        _save(folder / f"tables{i}.npz", columns)
        follow = list(adapter.follow(path, meta)) if hasattr(adapter, "follow") else []
        return {"tables": list(tables), "follow": follow, "error": None}
    except Exception as exc:  # noqa: BLE001 - reported for this file alone
        where = traceback.extract_tb(exc.__traceback__)[-1]
        error = (
            f"{type(exc).__name__}: {exc} ({Path(where.filename).name} "
            f"line {where.lineno})"
        )
        return {"tables": [], "follow": [], "error": error}


def _stay_offline(event, _):
    if event in ("socket.connect", "socket.getaddrinfo"):
        raise PermissionError(
            "an adapter cannot open connections. List what to download in "
            "source.toml or return it from follow()"
        )


if __name__ == "__main__":
    _main()
