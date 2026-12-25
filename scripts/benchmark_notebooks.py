"""Repeatable notebook execution and HTTP transfer measurements.

Run with the project's Python environment. Execution runs all notebook cells; it
does not measure the browser or Studio's selective execution of a view. HTTP
measures complete response transfer, not JavaScript or WebGL readiness.
"""

import argparse
import cProfile
import gzip
import json
import platform
import runpy
import statistics
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]


def summarize(samples):
    return {
        "median_ms": round(statistics.median(samples), 3),
        "min_ms": round(min(samples), 3),
        "max_ms": round(max(samples), 3),
        "samples_ms": [round(value, 3) for value in samples],
    }


def execution(subject, args):
    import marimo as mo

    from constellation_insights.notebook_state.session import KEY

    path = ROOT / "notebooks" / "phenomenologies" / subject / "notebook.py"
    params = {"ci_window": args.window}
    host = {
        "assets": "/assets",
        "imagery": False,
        "shell": "atlas",
        "page": subject,
        "satellite": None,
    }
    timings, sizes = [], []
    parse_start = time.perf_counter()
    app = runpy.run_path(str(path))["app"]
    parse_ms = (time.perf_counter() - parse_start) * 1000
    with (
        patch.object(mo, "running_in_notebook", return_value=True),
        patch.object(
            mo,
            "query_params",
            return_value=SimpleNamespace(to_dict=lambda: params, get=params.get),
        ),
        patch.object(
            mo,
            "app_meta",
            return_value=SimpleNamespace(request=SimpleNamespace(meta={KEY: host})),
        ),
    ):
        for iteration in range(args.warmup + args.runs):
            start = time.perf_counter()
            _, definitions = app.run()
            elapsed = (time.perf_counter() - start) * 1000
            output = definitions[args.symbol]._repr_html_().encode()
            if iteration >= args.warmup:
                timings.append(elapsed)
                sizes.append(len(output))
        if args.profile:
            args.profile.mkdir(parents=True, exist_ok=True)
            profile = cProfile.Profile()
            profile.runcall(app.run)
            profile.dump_stats(str(args.profile / f"{subject}.prof"))
    return {
        "subject": subject,
        "notebook": str(path.relative_to(ROOT)),
        "window": args.window,
        "parse_ms": round(parse_ms, 3),
        "all_cells": summarize(timings),
        "output_symbol": args.symbol,
        "output_bytes": sizes,
    }


def transfer(url, args):
    timings, sizes, decoded_sizes = [], [], []
    for iteration in range(args.warmup + args.runs):
        start = time.perf_counter()
        with urlopen(
            Request(url, headers={"Accept-Encoding": args.encoding}),
            timeout=args.timeout,
        ) as response:
            body = response.read()
            headers, status = response.headers, response.status
        elapsed = (time.perf_counter() - start) * 1000
        decoded = (
            gzip.decompress(body) if headers.get("Content-Encoding") == "gzip" else body
        )
        if iteration >= args.warmup:
            timings.append(elapsed)
            sizes.append(len(body))
            decoded_sizes.append(len(decoded))
    return {
        "url": url,
        "status": status,
        "transfer": summarize(timings),
        "wire_bytes": sizes,
        "decoded_bytes": decoded_sizes,
        "content_encoding": headers.get("Content-Encoding", "identity"),
        "cache_control": headers.get("Cache-Control"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=7)
    parser.add_argument("--warmup", type=int, default=1)
    parser.add_argument("--output", type=Path)
    commands = parser.add_subparsers(dest="kind", required=True)
    notebooks = commands.add_parser("execution", help="Run all cells with bundled data")
    notebooks.add_argument("subjects", nargs="+", help="Phenomenology directory names")
    notebooks.add_argument("--window", default="24h")
    notebooks.add_argument("--symbol", default="observations_view")
    notebooks.add_argument("--profile", type=Path, help="Write separate .prof runs")
    http = commands.add_parser(
        "http", help="Measure actual HTTP transfer, without a browser cache"
    )
    http.add_argument("urls", nargs="+")
    http.add_argument("--encoding", default="gzip")
    http.add_argument("--timeout", type=float, default=30)
    args = parser.parse_args()
    if args.runs < 1 or args.warmup < 0:
        parser.error("runs must be positive and warmup must be nonnegative")
    sys.path.insert(0, str(ROOT))
    measure, values = (
        (execution, args.subjects)
        if args.kind == "execution"
        else (transfer, args.urls)
    )
    report = {
        "schema": 1,
        "kind": args.kind,
        "python": platform.python_version(),
        "runs": args.runs,
        "warmup": args.warmup,
        "measurements": [measure(value, args) for value in values],
    }
    text = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.write_text(text)
    print(text, end="")


if __name__ == "__main__":
    main()
