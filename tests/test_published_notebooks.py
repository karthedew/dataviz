"""Run the composed studies against a pinned Icechunk publication."""

import json
import runpy
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

import icechunk as ic
import pandas as pd
import pytest

import constellation_insights as ci
from constellation_data.storage.history import RangeAtlas
from constellation_data.storage.store import Atlas, ingest
from notebooks.phenomenologies.lightning import data as lightning_data
from notebooks.phenomenologies.lightning import models
from notebooks.shared import publication
from notebooks.soh import data as soh_data

ROOT = Path(__file__).resolve().parents[1]
END = datetime(2026, 12, 16, 4, tzinfo=UTC)
START = END - timedelta(days=1)


@pytest.fixture(scope="module")
def published(tmp_path_factory):
    folder = tmp_path_factory.mktemp("published")
    shutil.copytree(ROOT / "data", folder, dirs_exist_ok=True)
    # Use one new case alongside the old exercise cases in earlier releases.
    path = folder / "storms.json"
    path.write_text(path.read_text().replace('"cochabamba"', '"case1"'))
    (folder / "samples/solar_wind.json").unlink()
    (folder / "operations.json").write_text(
        json.dumps(
            {
                "source_url": "https://example.org/operations",
                "records": [
                    {
                        "body": "60133",
                        "instrument": "EXIS",
                        "metric": "XRS operating mode",
                        "time": START.isoformat(),
                        "text": "Observing",
                    },
                    {
                        "body": "60133",
                        "metric": "Temperature",
                        "unit": "K",
                        "value": 280,
                        "time": (START + timedelta(hours=1)).isoformat(),
                    },
                    {
                        "body": "60133",
                        "metric": "Temperature",
                        "unit": "K",
                        "value": 290,
                        "time": END.isoformat(),
                    },
                ],
            }
        )
    )
    repo = ic.Repository.create(ic.in_memory_storage())
    snapshot = ingest(repo, folder, live=True)
    # Readers must stay on this release even after another one becomes available.
    for name in (
        "storms.json",
        "operations.json",
        "solar_events.json",
        "samples/imf_bz.json",
        "volcanoes.json",
    ):
        (folder / name).unlink()
    latest = ingest(repo, folder, live=True)
    return Atlas(repo, snapshot=snapshot), Atlas(repo, snapshot=latest)


@pytest.fixture
def pin(monkeypatch, published):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_STORAGE", "polaris")
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_SNAPSHOT", raising=False)
    original = Path.read_bytes

    def read(path):
        if path.is_relative_to(ROOT / "data"):
            pytest.fail(f"Live notebook read an example file: {path}")
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", read)

    def select(index=0):
        reader = published[index]
        monkeypatch.setattr(
            publication,
            "_read",
            lambda: (reader.repo, {END.isoformat(): reader.snapshot}),
        )
        return reader

    return select


def run(subject):
    notebook = ROOT / "notebooks/phenomenologies" / subject / "notebook.py"
    _, outputs = runpy.run_path(str(notebook))["app"].run()
    view = outputs["observations_view"]._repr_html_()
    assert "Offline sample" not in view
    return outputs


def test_weather_fire_and_earthquake_match_the_pinned_overview(pin):
    reader = pin()
    atlas = publication.selected(START, END)
    weather = run("weather")
    assert weather["source"]["snapshot"] == reader.snapshot
    assert len(weather["measured"]) == atlas.study("weather").sizes["obs"]
    assert weather["measured"].time.lt(END).all()
    fire = run("fire")
    assert fire["anomalies"].frp.tolist() == atlas.study("fire").value.values.tolist()
    assert fire["project"].read is None
    events = run("earthquake")["events"]
    assert events.url.tolist() == atlas.study("earthquake").url.values.tolist()


def test_regional_alerts_and_solar_activity_use_only_published_data(pin):
    reader = pin()
    regional = run("volcanology")
    reports = regional["week"].reports
    assert {"Not reported", "WATCH"} <= set(reports.alert)
    assert "ORANGE" in reports.color.values
    solar = run("space_weather")
    assert solar["week"].revision == reader.snapshot
    assert "solar_wind" not in solar["week"].wind
    assert solar["week"].kp["days"]
    assert not solar["shown"].flares.empty
    # The catalog is optional even if XRS flux was collected.
    pin(1)
    empty = run("space_weather")
    assert empty["week"].coverage == [] and empty["flares"].empty
    assert not empty["shown"].flux.empty
    assert empty["week"].kp is None


def test_historical_solar_chart_excludes_future_forecasts_and_incomplete_kp(
    pin, monkeypatch
):
    pin()
    start, end = "2026-12-11T00:00Z", "2026-12-12T03:30Z"
    monkeypatch.setattr(ci, "state", lambda *_: {"from": start, "to": end})
    shown = run("space_weather")["shown"]
    assert not shown.forecast and not shown.kp["days"]
    assert len(shown.kp["observed"]) == 9
    assert shown.kp["observed"][-1]["time"] == "2026-12-12T00:00:00Z"


def test_absent_summit_catalog_displays_a_notice_in_the_shared_controls(pin):
    pin(1)
    notebook = ROOT / "notebooks/phenomenologies/volcanology/notebook.py"
    _, outputs = runpy.run_path(str(notebook))["app"].run()
    assert "No volcano catalog" in outputs["controls"].text


def test_two_week_selection_preserves_earlier_events_without_reissuing_forecasts(
    pin, published, monkeypatch
):
    # Place the sparse snapshot in a subsequent weekly slot.
    first = pin()
    start, end = "2026-12-15T04:00Z", "2026-12-23T04:00Z"
    cuts = {END.isoformat(): first.snapshot, end: published[1].snapshot}
    monkeypatch.setattr(publication, "_read", lambda: (first.repo, cuts))
    monkeypatch.setattr(publication, "_query", lambda: {"ci_from": start, "ci_to": end})
    monkeypatch.setattr(ci, "state", lambda *_: {"from": start, "to": end})
    solar = run("space_weather")["shown"]
    assert not solar.flares.empty and solar.flares.peak.max() < END
    assert solar.kp["observed"] and not solar.kp["days"]
    assert not solar.forecast["days"]
    assert solar.wind["imf_bz"].sizes["obs"] > 0
    assert "solar_wind" not in solar.wind
    lightning = run("lightning")["result"]
    assert lightning.covered and lightning.origin == "Notebook calculation"
    assert not run("volcanology")["week"].reports.empty


def test_historical_notices_keep_unknown_levels_on_older_publications(published):
    notices = published[0].volcano_reports()
    repo = ic.Repository.create(ic.in_memory_storage())
    cuts = {}
    for offset, data in ((0, notices.drop_vars(["alert", "color"])), (7, notices)):
        session = repo.writable_session("main")
        data.assign_coords(time=data.time + pd.Timedelta(days=offset)).to_zarr(
            session.store, group="volcanology/reports", mode="w", consolidated=False
        )
        cutoff = END + timedelta(days=offset)
        cuts[cutoff.isoformat()] = session.commit("Notices")
    older = END - timedelta(days=7)
    joined = RangeAtlas(repo, cuts, older, cutoff).volcano_reports()
    assert joined.sizes["report"] == 2 * notices.sizes["report"]
    for field in ("alert", "color"):
        assert (
            joined[field].values.tolist()
            == [""] * notices.sizes["report"] + notices[field].values.tolist()
        )


def test_lightning_rates_keep_gaps_between_study_windows():
    minute = timedelta(minutes=1)
    windows = ((START, START + 2 * minute), (START + 5 * minute, START + 6 * minute))
    flashes = pd.DataFrame({"time": [START, START + 5 * minute]})
    counts = models.minute_counts(flashes, windows)
    assert counts.time.tolist() == [START, START + minute, START + 5 * minute]
    assert counts.flashes.tolist() == [1, 0, 1]


def test_published_storm_membership_survives_model_comparison(pin):
    reader = pin()
    study = run("lightning")
    source, result = study["source"], study["result"]
    assert source.revision == reader.snapshot
    assert set(source.flashes.storm.values) == {"case1"}
    published = reader.derived("storm_detection")
    selected = published.isel(obs=published.source_region == "case1")
    assert result.origin == "Published clusters"
    assert not result.events.empty
    assert result.members.flash_id.tolist() == selected.source_obs.values.tolist()
    assert study["resolve"]("bright").clusters is result.clusters
    assert study["resolve"]("compact").origin == "Notebook calculation"
    start, end = source.windows[0]
    assert (
        lightning_data.within(source, start + timedelta(minutes=5), end).baseline
        is None
    )
    pin(1)
    missing = run("lightning")
    assert not missing["result"].covered and missing["measured"].empty
    assert "No coverage" in missing["headline"]().text


def test_state_of_health_respects_publication_body_and_end(pin, tmp_path):
    pin()
    readings = soh_data.readings(tmp_path, "60133", START, END)
    assert readings.text.dropna().tolist() == ["Observing"]
    assert readings.value.dropna().tolist() == [280]
    assert soh_data.readings(tmp_path, "51850", START, END).empty
    track = soh_data.track(tmp_path, "60133", START, END)
    assert track.time.min() == START and track.time.max() < END
    assert soh_data.track(tmp_path, "missing", START, END).empty
    pin(1)
    assert soh_data.readings(tmp_path, "60133", START, END).empty


def test_empty_intervals_still_offer_science_views(pin, monkeypatch):
    pin()
    start, end = "2026-12-15T12:02Z", "2026-12-15T12:03Z"
    monkeypatch.setattr(ci, "state", lambda *_: {"from": start, "to": end})
    assert run("fire")["anomalies"].empty
    assert run("lightning")["events"].empty


def test_globe_keeps_published_storms_and_omits_legacy_practice_cases(published):
    from types import SimpleNamespace

    from constellation_data.domain import ProductLayer
    from constellation_insights.config.application import load_app

    first, second = published
    layer = next(
        layer for layer in load_app().layers if layer.product.geometry == "outlines"
    )
    left, right = (int(t.timestamp() * 1000) for t in (START, END))
    data = ProductLayer(first, layer).model(left, right)
    assert data["rows"] and all(r["key"].startswith("case1-") for r in data["rows"])
    later = END + timedelta(days=1)
    merged = SimpleNamespace(
        period={"end": int(later.timestamp() * 1000)},
        parts=[(START, END, first), (END, later, second)],
    )
    assert ProductLayer(merged, layer).model(left, merged.period["end"]) == data
