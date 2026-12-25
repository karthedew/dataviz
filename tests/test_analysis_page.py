"""Analysis is a page of the app. It opens on the data and time range of the globe."""

import re
import runpy
import shlex
from types import SimpleNamespace

import icechunk as ic
import marimo as mo
import pytest
from test_page_composition import request

import constellation_insights as ci
from constellation_data import overview
from constellation_data.storage import mode, store
from constellation_insights.config.catalog import ROOT
from notebooks.shared import publication

NOTEBOOK = ROOT / "notebooks/analysis.py"


@pytest.fixture
def analysis(tmp_path, monkeypatch):
    """Run the notebook with an address, as the app or an editor does."""
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORAGE", "local")
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORE", str(tmp_path / "atlas"))
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_LAKE", str(tmp_path / "lake"))
    for name in ("SNAPSHOT", "DEV_CONFIG"):
        monkeypatch.delenv(f"CONSTELLATION_INSIGHTS_{name}", raising=False)

    def run(**query):
        params = SimpleNamespace(to_dict=lambda: query, get=query.get)
        monkeypatch.setattr(mo, "running_in_notebook", lambda: True)
        monkeypatch.setattr(mo, "query_params", lambda: params)
        _, defs = runpy.run_path(str(NOTEBOOK))["app"].run()
        return defs

    return run


def flags(defs):
    return shlex.split(defs["edit_command"])


def test_the_toolbar_links_to_analysis():
    status, page = request(ci.app(), "/p/analysis/")
    assert status == 200
    (link,) = re.findall('<a [^>]*data-page="analysis"[^>]*>', page)
    assert 'data-toolbar-icon="chart-line"' in link
    assert "/notebooks/analysis/?ci_window=24h" in link
    status, frame = request(ci.app(), "/notebooks/analysis/")
    assert status == 200 and re.search(r'"mode":\s*"read"', frame)


def test_it_shows_the_bundled_week_in_the_chosen_range(analysis, tmp_path):
    defs = analysis(ci_window="6h", _ci_host="token")
    atlas = defs["atlas"]
    assert atlas.repo is overview._sample().repo
    assert atlas.period["end"] - atlas.period["start"] == 6 * 3_600_000
    assert len(defs["results"]) > 0
    assert not (tmp_path / "atlas").exists(), "reading must not create a store"
    # That week lives in the server's memory, so an editor opens its own copy.
    command = flags(defs)
    assert "--sample=1" in command
    assert not any(flag.startswith("--snapshot") for flag in command)
    copy = analysis(sample="1", study="weather")
    assert copy["atlas"].repo is overview._sample().repo


def test_an_address_with_a_snapshot_opens_exactly_that(analysis):
    pin = store.Atlas().snapshot
    defs = analysis(snapshot=pin, study="earthquake")
    assert defs["atlas"].snapshot == pin and defs["study"] == "earthquake"
    assert f"--snapshot={pin}" in flags(defs)


def test_the_app_shows_what_this_computer_collected(analysis, monkeypatch):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORAGE", "collected")
    assert mode.published() and not mode.enabled()
    overview._document.cache_clear()
    publication._publications.cache_clear()
    path = store._path()
    path.mkdir(parents=True)
    repo = ic.Repository.create(ic.local_filesystem_storage(str(path)))
    pin = store.ingest(repo, live=True)
    monkeypatch.setattr(overview, "_sample", lambda: pytest.fail("Used the sample"))
    status, page = request(ci.app(), "/p/overview/", "window=24h")
    assert status == 200 and pin in page
    start, end = "2026-12-15T00:00:00Z", "2026-12-15T06:00:00Z"
    host = {"_ci_host": "t", "_ci_snapshot": pin, "ci_from": start, "ci_to": end}
    defs = analysis(**host)
    assert defs["atlas"].snapshot == pin
    assert f"--snapshot={pin}" in flags(defs)


def test_collected_weeks_without_a_live_mark_are_shown(monkeypatch):
    """Publications from before December 18, 2026 have no mark."""
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORAGE", "collected")
    assert mode.viewable({}) and mode.viewable({"live": True})
    assert not mode.viewable({"live": False})
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORAGE", "polaris")
    assert not mode.viewable({}) and mode.viewable({"live": True})


def test_an_empty_store_is_not_filled_with_the_sample(monkeypatch, tmp_path):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORAGE", "collected")
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORE", str(tmp_path / "atlas"))
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_SNAPSHOT", raising=False)
    with pytest.raises(LookupError, match="pipeline run"):
        store.Atlas()
    assert request(ci.app(), "/p/overview/")[0] == 503


def test_an_unknown_storage_mode_lists_the_choices(monkeypatch):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORAGE", "lake")
    with pytest.raises(ValueError, match="local, collected or polaris"):
        mode.published()
