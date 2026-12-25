"""Read one actual publication through the app's workload identity before switching."""

import argparse
import json
import os
import runpy
from datetime import UTC, datetime, timedelta
from urllib.request import urlopen

from constellation_data.overview import Publications
from constellation_data.storage.mode import enabled
from constellation_data.storage.store import Atlas
from constellation_insights.config.application import load_app
from constellation_insights.server.shell import render_shell


def latest(info, at=None):
    cutoff = datetime.fromisoformat(info["end"])
    if info.get("live") is not True or not (
        timedelta() <= (at or datetime.now(UTC)) - cutoff < timedelta(hours=2)
    ):
        raise RuntimeError("Waiting for a current live publication")


def http():
    def get(path):
        with urlopen(f"http://127.0.0.1:8766{path}", timeout=120) as response:
            return response.read().decode()

    info = json.loads(get("/api/snapshot"))
    latest(info)
    app = load_app("constellation-insights.toml")
    for name in (app.home_id, *(page.id for page in app.pages)):
        shell = get(f"/p/{name}/?window=24h")
        if f"_ci_snapshot={info['snapshot']}" not in shell:
            raise RuntimeError(f"Check {name} against the current snapshot and retry")
    print("Dataviz serving", info["snapshot"], info["end"])


def check(at=None):
    if not enabled() or not os.environ.get("CONSTELLATION_INSIGHTS_CATALOG"):
        raise RuntimeError("Select the verified Polaris deployment")
    atlas = Atlas()
    info = atlas.publication
    latest(info, at)
    os.environ["CONSTELLATION_INSIGHTS_SNAPSHOT"] = atlas.snapshot
    app, state, selection = Publications().resolve(
        load_app("constellation-insights.toml"), {"window": "24h"}, {}
    )
    render_shell(app, None, state, selection=selection)
    print("Overview", atlas.snapshot, info["end"])
    for page in app.pages:
        _, values = runpy.run_path(str(page.notebook))["app"].run()
        view = values.get("observations_view")  # Analysis has cells, not a view
        if view is not None and "Offline sample" in view._repr_html_():
            raise RuntimeError(f"{page.id} selected example data")
        print(page.id, "OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--http", action="store_true")
    if parser.parse_args().http:
        http()
    else:
        check()
