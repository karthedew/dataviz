import json
import re
import runpy
from datetime import UTC, datetime
from html import unescape
from pathlib import Path
from types import SimpleNamespace

import marimo as mo
import pandas as pd
import pytest
from test_page_composition import request

import constellation_insights as ci
from constellation_insights.config.application import load_app
from constellation_insights.config.views import studio_views
from notebooks.phenomenologies.space_weather import data, solar
from notebooks.shared.window import interval

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "constellation-insights.toml"
NOTEBOOK = ROOT / "notebooks/phenomenologies/space_weather/notebook.py"
WEEK = data.load(ROOT)


def views(html, tag):
    """The data each browser component of one kind receives."""
    found = re.findall(rf"<{tag}[^>]*? data-view='([^']*)'", html)
    return [json.loads(unescape(text)) for text in found]


def run(monkeypatch, **query):
    """The workspace of a notebook session that the application opened.

    The whole bundled week unless the query names another range.
    """
    if not {"ci_window", "ci_from"} & query.keys():
        query["ci_window"] = "7d"
    meta = SimpleNamespace(request=SimpleNamespace(meta={}))
    params = SimpleNamespace(to_dict=lambda: query, get=query.get)
    monkeypatch.delenv("CONSTELLATION_INSIGHTS_DEV_CONFIG", raising=False)
    monkeypatch.setattr(mo, "app_meta", lambda: meta)
    monkeypatch.setattr(mo, "running_in_notebook", lambda: True)
    monkeypatch.setattr(mo, "query_params", lambda: params)
    _, defs = runpy.run_path(str(NOTEBOOK))["app"].run()
    return defs, defs["observations_view"]._repr_html_()


def test_the_menu_lists_all_studies_and_the_space_weather_view():
    app = load_app(CONFIG)
    assert {page.id for page in app.pages} == {
        "lightning",
        "fire",
        "space_weather",
        "weather",
        "earthquake",
        "volcanology",
        "analysis",
    }
    page = next(page for page in app.pages if page.id == "space_weather")
    assert page.views == studio_views(NOTEBOOK)
    assert page.views.names == ("observations",)
    status, shell = request(ci.app(CONFIG), "/p/space_weather/")
    assert status == 200
    menu = shell.split("</template>", 1)[0].split('<nav data-menu="satellites">')[0]
    assert re.findall('data-page="([^"]+)"', menu) == [p.id for p in app.pages]
    # One view needs no selector.
    (link,) = re.findall('<a [^>]*data-page="space_weather"[^>]*>', menu)
    assert "data-views=" not in link


def test_the_bundled_week_has_its_catalog_and_flux():
    assert (len(WEEK.flares), len(WEEK.regions), len(WEEK.flux)) == (41, 27, 671)
    assert WEEK.flares["id"].is_unique
    assert WEEK.flares["peak"].is_monotonic_decreasing
    assert WEEK.instrument == "GOES-18 XRS"
    assert re.fullmatch("[0-9a-f]{12}", WEEK.revision)


def test_the_range_keeps_flares_by_peak_and_flux_by_time():
    start = datetime(2026, 12, 11, 10, 1, tzinfo=UTC)
    end = datetime(2026, 12, 11, 16, 2, tzinfo=UTC)
    assert interval({"from": "2026-12-11T10:01Z", "to": "2026-12-11T16:02Z"}) == (
        start,
        end,
    )
    shown = data.within(WEEK, start, end)
    assert shown.flares["id"].tolist() == ["20261211T130600-640"]
    assert len(shown.flux) == 24
    assert shown.flux["time"].between(start, end, inclusive="left").all()
    # Reports stay whole: a flare can name the report of the following day.
    assert shown.regions is WEEK.regions


def test_an_empty_state_uses_the_declared_default_window():
    assert interval({}) == interval({"window": "24h"})


def test_the_region_comes_from_the_flares_own_id_and_report():
    groups = solar.sunspot_groups(WEEK.flares, WEEK.regions).set_index("id")
    # Reported at the limb, far from 4587's daily center, and still 4587's flare.
    flare = groups.loc["20261215T235300-970"]
    assert (flare["NOAA region"], flare["Location"]) == ("4587", "S03W88")
    assert flare["Sunspot report"] == pd.Timestamp("2026-12-15", tz="UTC")
    # A flare that peaked on 9 Dec names the report of 10 Dec. That one is used.
    early = groups.loc["20261209T161600-380"]
    assert early["Sunspot report"] == pd.Timestamp("2026-12-10", tz="UTC")
    assert (early["Location"], early["Sunspots"]) == ("S11W06", 14)


def test_a_position_or_time_never_assigns_a_region():
    flares = pd.DataFrame(
        {
            "id": ["near", "named", "missing", "empty", "blank"],
            "region": [None, "2", "3", "", " "],
            "region_time": ["2026-12-10T00:00:00Z"] * 5,
        }
    )
    regions = pd.DataFrame(
        {
            "id": ["1", "2", "2"],
            "time": pd.to_datetime(
                ["2026-12-10", "2026-12-10", "2026-12-11"], utc=True
            ),
            "location": ["N10W10", "S20E40", "S20E30"],
            "lat": [10, -20, -20],
            "lon": [10, -40, -30],
            "area": [100, 50, 60],
            "spots": [5, 3, 4],
            "magnetic": ["B", "A", "A"],
            "classification": ["Cso", "Hrx", "Hrx"],
        }
    )
    groups = solar.sunspot_groups(flares, regions).set_index("id")
    assert groups.loc["near", "NOAA region"] == "Not reported"
    assert groups.loc["near", "Sunspot report"] == (
        "The flare has no reported sunspot group"
    )
    assert groups.loc["near", "Location"] is None
    # An empty or blank region names no group, as the weekly solar disk reads it.
    assert groups.loc["empty"].equals(groups.loc["near"])
    assert groups.loc["blank"].equals(groups.loc["near"])
    assert groups.loc["named", "Location"] == "S20E40"
    assert groups.loc["missing", "Sunspot report"] == (
        "No report of region 3 for this flare in the data"
    )
    assert list(groups.reset_index()) == solar.GROUP


def test_a_region_without_its_report_time_is_not_matched():
    groups = solar.sunspot_groups(WEEK.flares, WEEK.regions).set_index("id")
    unmatched = groups.loc["20261209T145300-360"]
    assert unmatched["NOAA region"] == "4584"
    assert unmatched["Sunspot report"] == (
        "No report of region 4584 for this flare in the data"
    )


def test_flares_without_a_position_stay_in_the_catalog_and_off_the_disk(
    monkeypatch,
):
    _, html = run(monkeypatch)
    unplaced = WEEK.flares[WEEK.flares["lat"].isna()]["id"].tolist()
    assert unplaced == ["20261211T203500-680", "20261209T145300-360"]
    (disk,) = views(html, "ci-disk")
    assert (len(disk["pins"]), disk["hidden"]) == (39, 2)
    assert not set(unplaced) & {pin[0] for pin in disk["pins"]}
    (table,) = views(html, "ci-table")
    assert set(unplaced) <= set(table["ids"]) and len(table["ids"]) == 41
    assert table["page"] is None
    # Both peaks are still X-ray markers, so the flux chart can select them.
    (series,) = views(html, "ci-series")
    assert set(unplaced) <= {key for key, _ in series["marks"]}


def test_the_workspace_links_disk_catalog_details_and_flux(monkeypatch):
    defs, html = run(monkeypatch, _ci_host="space-weather-host")
    flare = defs["flare"]
    assert (flare.name, flare.key, flare.version) == ("flare", "id", WEEK.revision)
    areas = defs["observations_view"].layout.areas.outputs
    assert areas["main"].min_height == 880
    assert areas["main"].compact_min_height == 620
    assert (
        defs["observations_view"].layout.areas.columns
        == "minmax(0, 3fr) minmax(0, 1fr)"
    )
    assert all(
        not areas[name].framed for name in ("main", "forecast", "activity", "plots")
    )
    assert areas["sidebar"].framed
    # The presentation frame keeps one host-aware workspace and one runtime for
    # every linked output, rather than creating a store for each panel.
    assert html.count('class="ci-study"') == 1
    assert html.count('class="ci-workspace"') == 1
    assert '<div class="ci-workspace" data-host="space-weather-host">' in html
    assert html.count('<script src="data:text/javascript;base64,') == 1
    assert "<h1>Space weather</h1>" in html
    assert "Solar flares, sunspot groups and X-ray flux" in html
    assert "NOAA SWPC · GOES-18 XRS" in html
    assert re.findall(r'data-area="([^"]+)"', html) == [
        "forecast",
        "geomagnetic",
        "main",
        "sidebar",
        "activity",
        "plots",
    ]
    selections = re.findall(r"data-selection='([^']*)'", html)
    scopes = {json.loads(unescape(text))["scope"] for text in selections}
    # The disk, two details, the catalog and the X-ray markers share one selection.
    assert len(selections) == 5 and scopes == {flare.scope}
    (table,) = views(html, "ci-table")
    assert table["columns"] == ["Class", "Peak (UTC)", "Region"]
    assert table["rows"][0] == ["B6.2", "15 Dec 23:53", "4587"]
    assert table["filter"]["name"] == "span"
    (series,) = views(html, "ci-series")
    assert series["brush"]["name"] == "span" and series["unit"] == "µW/m²"
    assert len(series["points"]) == 671 and len(series["marks"]) == 41
    assert len(views(html, "ci-solar-activity")) == 1
    assert html.index("<ci-solar-activity") < html.index("<ci-series")
    described, group = (
        details["rows"]["20261215T235300-970"] for details in views(html, "ci-details")
    )
    assert "B6.2" in described and "S05W90" in described and "24 min" in described
    assert "4587" in group and "S03W88" in group
    # Both readouts leave out the internal flare key.
    fields = [details["fields"] for details in views(html, "ci-details")]
    assert fields[0][:2] == ["Location", "Duration"]
    assert fields[1][:4] == ["Sunspots", "Spot area", "Magnetic class", "Spot class"]
    assert all(
        detail["presentation"]["layout"] == "compact"
        for detail in views(html, "ci-details")
    )
    assert ">Selected flare</h4>" not in html and ">Sunspot group</h4>" not in html
    assert "20261215T235300-970" not in described
    assert "20261215T235300-970" not in group


def test_sunspot_summary_explains_codes_and_retains_the_original_report():
    flare = ci.ui.selection("flare", source=WEEK.flares, key="id")
    (view,) = views(
        solar.sunspot_details(WEEK.flares, WEEK.regions, selection=flare)._repr_html_(),
        "ci-details",
    )
    records = {key: dict(zip(view["fields"], row)) for key, row in view["rows"].items()}
    dro = next(row for row in records.values() if row["Spot code"] == "Dro")
    assert dro["Magnetic class"] == "Beta" and dro["Magnetic code"] == "B"
    assert dro["Spot class"] == "Two-ended, open"
    assert (
        dro["Magnetic field"]
        == "Beta: positive and negative magnetic polarities, clearly separated."
    )
    assert "up to 10°" in dro["Appearance"]
    assert "rim is incomplete" in dro["Appearance"]
    assert "Few or no small spots" in dro["Appearance"]
    assert dro["Title"].startswith("NOAA region ")
    assert dro["When"].startswith("Report · ") and dro["When"].endswith("00:00 UTC")
    assert dro["Spot area"].endswith("µHem")
    assert "millionth of a solar hemisphere" in dro["Reading the units"]
    assert {
        "Magnetic code",
        "Spot code",
        "Appearance",
        "Magnetic field",
        "Location",
    } <= set(view["presentation"]["secondary"])
    first = records["20261215T235300-970"]
    assert first["Title"] == "NOAA region 4587"
    assert first["When"] == "Report · 15 Dec 2026 · 00:00 UTC"
    assert first["Position on Sun"] == "3° south · 88° west"
    assert (first["Location"], first["Sunspot report"]) == (
        "S03W88",
        "2026-12-15 00:00:00 UTC",
    )
    missing = records["20261209T145300-360"]
    assert missing["When"] == "No matching daily report"
    assert (
        missing["Sunspot report"]
        == "No report of region 4584 for this flare in the data"
    )
    assert missing["Magnetic field"] == missing["Appearance"] == "Not reported"


def test_solar_cards_keep_missing_unknown_and_empty_reports_honest():
    flares = WEEK.flares.head(1)
    regions = WEEK.regions.copy()
    regions["magnetic"] = "unknown"
    regions["classification"] = "???"
    regions["spots"] = 0
    flare = ci.ui.selection("flare", source=flares, key="id")
    (view,) = views(
        solar.sunspot_details(flares, regions, selection=flare).text, "ci-details"
    )
    row = dict(zip(view["fields"], next(iter(view["rows"].values()))))
    assert row["Sunspots"] == 0
    assert row["Magnetic code"] == "unknown" and row["Spot code"] == "???"
    assert row["Magnetic class"] == row["Spot class"] == "See report"
    assert (
        row["Magnetic field"]
        == row["Appearance"]
        == "Classification not decoded; see report details."
    )
    for component in (
        solar.sunspot_details(flares.iloc[:0], regions, selection=flare),
        solar.flare_details(flares.iloc[:0], selection=flare),
    ):
        assert views(component.text, "ci-details")[0]["rows"] == {}


def test_flare_card_uses_readable_utc_and_keeps_the_reported_position():
    flare = ci.ui.selection("flare", source=WEEK.flares, key="id")
    (view,) = views(
        solar.flare_details(WEEK.flares, selection=flare).text, "ci-details"
    )
    row = dict(zip(view["fields"], view["rows"]["20261215T235300-970"]))
    assert row["Title"] == "B6.2"
    assert row["When"] == "15 Dec · 23:53 UTC"
    assert row["Summary"] == "flare"
    assert row["Duration"] == "24 min"
    assert row["Location"] == "5° south · 90° west"
    assert row["Position"] == "S05W90"
    proxy = next(
        dict(zip(view["fields"], values))
        for values in view["rows"].values()
        if "Region center, as a proxy" in values
    )
    assert proxy["Location source"] == (
        "Exact flare coordinates were unavailable; this estimate uses the sunspot group's center."
    )
    assert "Position from" in view["presentation"]["secondary"]
    long = WEEK.flares.head(1).copy()
    long["end"] = long["start"] + pd.Timedelta(minutes=146)
    (view,) = views(solar.flare_details(long, selection=flare).text, "ci-details")
    row = dict(zip(view["fields"], next(iter(view["rows"].values()))))
    assert row["Duration"] == "2 h 26 min"
    assert row["Reported duration"] == "146 min"


def test_replay_uses_the_selected_interval_and_the_same_dated_flares(monkeypatch):
    defs, html = run(
        monkeypatch, ci_from="2026-12-11T10:01Z", ci_to="2026-12-11T16:02Z"
    )
    (disk,) = views(html, "ci-disk")
    replay = disk["replay"]
    assert replay["start"] == "2026-12-11T10:01:00+00:00"
    assert replay["end"] == "2026-12-11T16:02:00+00:00"
    assert [event["id"] for event in replay["events"]] == defs["flares"].id.tolist()
    assert replay["events"][0]["peak"] == "2026-12-11T13:06:00+00:00"
    assert len(replay["regions"]) == len(WEEK.regions)
    assert replay["regions"][0]["time"] == "2026-12-10T00:00:00+00:00"
    # The motion model needs reports either side of the chosen interval; these
    # are never assigned to individual flares by proximity.
    assert any(
        pd.Timestamp(row["time"]) < defs["shown"].start for row in replay["regions"]
    )


def test_forecast_keeps_its_issue_dates_independent_of_the_observation_range(
    monkeypatch,
):
    defs, html = run(monkeypatch, ci_window="6h")
    (view,) = views(html, "ci-space-weather-forecast")
    assert view == {"kp": WEEK.kp, "forecast": WEEK.forecast}
    (timeline,) = views(html, "ci-planetary-kp")
    assert timeline == {"kp": WEEK.kp}
    assert defs["shown"].kp is defs["week"].kp
    assert defs["shown"].forecast is defs["week"].forecast
    days = view["kp"]["days"]
    assert [day["date"] for day in days] == [f"2026-12-{day}" for day in range(16, 23)]
    assert [day["kp"] for day in days] == [2.67, 4, 2.67, 2, 2, 2, 2]
    assert [day["product"] for day in days] == ["3-day"] * 3 + ["27-day"] * 4
    assert [day["issued"] for day in days] == ["2026-12-16T12:30:00Z"] * 3 + [
        "2026-12-14T02:30:00Z"
    ] * 4
    assert view["forecast"]["issued"] == "2026-12-15T22:00:00Z"
    assert len(view["forecast"]["days"]) == 3
    assert all(
        day["c"] is None and (day["m"], day["x"], day["proton"]) == (5, 1, 1)
        for day in view["forecast"]["days"]
    )
    assert html.index('data-area="forecast"') < html.index("<ci-disk")
    assert html.index("<ci-space-weather-forecast") < html.index("<ci-planetary-kp")
    assert html.index("<ci-planetary-kp") < html.index("<ci-disk")


def test_geomagnetic_timeline_preserves_measured_and_full_forecast_products():
    (view,) = views(solar.geomagnetic(WEEK)._repr_html_(), "ci-planetary-kp")
    assert view == {"kp": WEEK.kp}
    measured = view["kp"]["observed"]
    assert len(measured) == 52
    assert measured[0] == {"time": "2026-12-10T00:00:00Z", "kp": 2}
    assert measured[-1] == {"time": "2026-12-16T09:00:00Z", "kp": 2.33}
    assert [row["time"] for row in measured if row["kp"] == 0] == [
        "2026-12-13T06:00:00Z",
        "2026-12-13T09:00:00Z",
        "2026-12-13T12:00:00Z",
    ]
    assert view["kp"]["end"] == "2026-12-16T14:00:00Z"
    # The bundled source only publishes daily maxima. It must not acquire
    # synthetic three-hour forecast intervals.
    assert view["kp"]["intervals"] == []
    outlook = view["kp"]["outlook"]
    assert len(outlook) == 27
    assert outlook[0] == {"date": "2026-12-14", "kp": 4}
    assert outlook[-1] == {"date": "2027-01-09", "kp": 2}
    # The overlapping outlook remains distinct from the newer short forecast.
    assert next(row["kp"] for row in outlook if row["date"] == "2026-12-16") == 3
    assert view["kp"]["days"][0]["kp"] == 2.67


def test_three_hour_forecast_intervals_remain_distinct_from_daily_maxima(tmp_path):
    folder = tmp_path / "data"
    (folder / "samples").mkdir(parents=True)
    document = json.loads((ROOT / "data/solar_events.json").read_bytes())
    document["forecast"]["kp_intervals"] = {
        "2026-12-16T00:00Z": 1,
        "2026-12-16T03:00Z": 2.67,
    }
    (folder / "solar_events.json").write_text(json.dumps(document))
    for name in ("kp.json", "samples/space_weather.json"):
        (folder / name).write_bytes((ROOT / "data" / name).read_bytes())
    sample = data.load(tmp_path)
    (view,) = views(solar.geomagnetic(sample)._repr_html_(), "ci-planetary-kp")
    assert view["kp"]["intervals"] == [
        {"time": "2026-12-16T00:00:00Z", "kp": 1},
        {"time": "2026-12-16T03:00:00Z", "kp": 2.67},
    ]
    assert view["kp"]["observed"] == WEEK.kp["observed"]
    assert view["kp"]["days"] == WEEK.kp["days"]
    assert view["kp"]["outlook"] == WEEK.kp["outlook"]


def test_a_link_to_a_flare_outside_the_data_is_unavailable(monkeypatch):
    defs, _ = run(monkeypatch, **{"sel.flare": "gone-1"})
    assert defs["flare"].spec()["status"] == "unavailable"
    defs, _ = run(
        monkeypatch,
        **{"sel.flare": "20261215T235300-970", "sel.flare.v": "older"},
    )
    assert defs["flare"].spec()["status"] == "unavailable"
    defs, _ = run(monkeypatch, **{"sel.flare": "20261215T235300-970"})
    assert defs["flare"].spec()["status"] == "selected"


@pytest.mark.parametrize(
    ("query", "count"),
    [
        ({"ci_window": "24h"}, 4),
        ({"ci_window": "6h"}, 1),
        ({"ci_from": "2026-12-11T10:01Z", "ci_to": "2026-12-11T16:02Z"}, 1),
    ],
)
def test_the_application_range_chooses_the_flares(monkeypatch, query, count):
    defs, html = run(monkeypatch, **query)
    assert len(defs["flares"]) == count
    assert f"Flares · {count} in this time range" in html


def test_no_flux_in_the_range_is_said_plainly(monkeypatch):
    defs, html = run(
        monkeypatch, ci_from="2026-12-09T04:00Z", ci_to="2026-12-09T04:20Z"
    )
    assert defs["shown"].flux.empty and not len(defs["flares"])
    assert "No X-ray flux samples in this time range." in html
    assert "<ci-series" not in html
