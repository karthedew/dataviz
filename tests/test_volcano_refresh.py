"""Offline checks for geographic attribution and USGS publication times."""

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest


@pytest.fixture
def hans(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from scripts.observations import volcanoes

    return volcanoes


def test_site_scope_overrides_other_names_in_summary(hans):
    summary = "<p>Kīlauea and Mauna Loa</p>"
    site = {"id": "kilauea", "name": "Kīlauea", "code": "hi3"}
    assert hans.covers({"summary": summary, "volcano_cd": "hi3"}, site) == "site"
    assert hans.covers({"summary": summary, "volcano_cd": "hi6"}, site) is None
    assert hans.covers({"summary": summary, "volcano_cd": None}, site) == "regional"
    assert hans.covers({"summary": "Mauna Loa only", "volcano_cd": None}, site) is None


def test_published_once_per_explicitly_named_site(hans, monkeypatch):
    sites = [
        {"id": "kilauea", "name": "Kīlauea", "observatory": "HVO", "code": "hi3"},
        {"id": "mauna-loa", "name": "Mauna Loa", "observatory": "HVO", "code": "hi6"},
    ]
    start = datetime.fromisoformat("2026-12-09T04:00:00Z")
    end = start + timedelta(days=7)
    publication = {
        "sentUnixtime": int(start.timestamp()),
        "noticeIdentifier": "bulletin",
        "permLink": hans.HANS + "notice/bulletin",
        "obsAbbr": "hvo",
        "noticeTypeCd": "IS",
    }
    rows = [
        {**publication, "permLink": hans.HANS + "vona/bulletin"},
        publication,
        publication,
        {
            **publication,
            "sentUnixtime": int(end.timestamp()),
            "noticeIdentifier": "next",
        },
    ]
    part = {
        "volcano_cd": None,
        "summary": "<p>Mauna Loa &amp; Kīlauea</p>",
        "alert_level": "UNASSIGNED",
        "color_code": "UNASSIGNED",
    }
    parts = {"notice_identifier": "bulletin", "sections": [part]}
    monkeypatch.setattr(hans, "search", lambda *_: rows)
    monkeypatch.setattr(hans, "fetch", lambda url: json.dumps(parts))
    edits = {("kilauea", "bulletin"): {"title": "HVO", "summary": "Edited text"}}
    first, second = hans.reports(start, end, sites, edits)
    assert first["time"] == "2026-12-09T04:00:00Z"
    assert first["summary"] == "Edited text" and first["reviewed"]
    assert second["summary"] == "Mauna Loa & Kīlauea"
    assert second["scope"] == "regional" and second["alert"] is None
    assert second["url"] == publication["permLink"]


def test_saved_notice_links_and_times(hans):
    data = json.loads(hans.OUTPUT.read_text(encoding="utf-8"))
    sites = {site["id"] for site in data["volcanoes"]}
    seen = set()
    for row in data["reports"]:
        key = row["volcano"], row["notice_id"]
        assert row["volcano"] in sites and key not in seen
        assert row["url"] == hans.HANS + "notice/" + row["notice_id"]
        assert data["start"] <= row["time"] < data["end"]
        seen.add(key)
    assert seen
