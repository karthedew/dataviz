from constellation_insights.config.catalog import ROOT


def test_archive_matches_and_marks_approximate_centers(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    from scripts.observations.solar_locations import assignments, enrich, regions, stamp

    day = stamp("2026-10-01")
    reports = list(regions("4535 N11W57 351 0060 Dao 06 06 Beta-Gamma", day))
    line = "9930 +     1125   1137      1145  G18  5   XRA  1-8A      B5.0    5.2E-04   4535"
    ((key, region),) = assignments(line, day)
    flare = {
        "id": "202610011125",
        "start": "2026-10-01T11:25Z",
        "peak": "2026-10-01T11:37Z",
        "observatory": "GOES-19",
        "position_source": None,
    }
    unmatched = dict(flare, peak="2026-10-01T11:38Z")
    doc = {
        "start": "2026-10-01",
        "end": "2026-10-08",
        "events": [flare, unmatched],
        "regions": [],
        "sources": [],
    }
    locations = {(flare["id"], stamp(flare["peak"])): {(42.6, 13.6, "N14W43")}}
    enrich(doc, locations, reports, {key: {region}})
    assert flare["location"] == "N14W43" and flare["position_source"] == "event"
    assert flare["region"] == "4535" and flare["region_time"] == reports[0]["time"]
    assert unmatched["position_source"] is None
    flare["position_source"] = None
    enrich(doc, {}, reports, {key: {region}})
    assert flare["location"] == "N11W57" and flare["position_source"] == "region"
