"""Stop only this user's standalone previews and the Dataviz Compose service."""

import argparse
import os
import signal
import subprocess
import time
from pathlib import Path

CHECKOUTS = (Path(__file__).resolve().parents[1], Path.home() / "repo/dataviz")


def preview(argv, cwd):
    if not argv or not any(cwd.is_relative_to(root) for root in CHECKOUTS):
        return False
    if Path(argv[0]).name.startswith("python"):
        argv = argv[1:]
        if argv[:1] == ["-m"]:
            argv = argv[1:]
    if not argv or not argv[0]:
        return False
    command, args = Path(argv[0]).name, [a for a in argv[1:] if a]
    if command in {
        "dataviz",
        "constellation-insights",
        "constellation_insights",
        "constellation_data",
    }:
        if not args or (len(args) == 2 and args[0] == "--port" and args[1].isdigit()):
            return True
        return args[0] in {"serve", "preview"}
    if not args:
        return False
    if command == "ci" and args[0] == "dev":
        return "--preview" in args
    return (command, args[0]) in {
        ("ci", "app"),
        ("marimo", "run"),
        ("marimo", "edit"),
    }


def owned(proc):
    try:
        if proc.stat().st_uid != os.getuid():
            return False
        args = proc.joinpath("cmdline").read_bytes().split(b"\0")
        return preview(
            [os.fsdecode(arg) for arg in args if arg],
            (proc / "cwd").resolve(strict=True),
        )
    except FileNotFoundError, PermissionError, ProcessLookupError:
        return False


def services():
    output = subprocess.check_output(
        [
            "docker",
            "ps",
            "--filter",
            "label=com.docker.compose.service=dataviz",
            "--format",
            '{{.ID}}\t{{.Label "com.docker.compose.project"}}\t{{.Label "com.docker.compose.project.working_dir"}}',
        ],
        text=True,
    )
    for line in output.splitlines():
        identifier, project, folder = line.split("\t")
        if project == "constellation-insights" or Path(folder) in CHECKOUTS:
            yield identifier


def main(stop):
    containers = list(services())
    processes = [proc for proc in Path("/proc").glob("[0-9]*") if owned(proc)]
    for proc in processes:
        print("Local Dataviz preview", proc.name)
        if stop and owned(proc):
            os.kill(int(proc.name), signal.SIGTERM)
    for identifier in containers:
        print("Dataviz container", identifier)
        if stop:
            subprocess.run(["docker", "stop", identifier], check=True)
    if stop:
        for _ in range(60):
            if not any(owned(proc) for proc in processes):
                return
            time.sleep(0.25)
        raise SystemExit("A preview did not exit after SIGTERM")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stop", action="store_true")
    main(parser.parse_args().stop)
