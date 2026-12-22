"""State of health and calibration, from the GOES files to the weekly document.

The GOES-19 files were recorded on 17 December 2026 and trimmed to the fields the
adapter reads. The SUVI image keeps only its header.
"""

import json
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from test_fetch import Feed

from constellation_insights.collection import fetch, pipeline
from constellation_insights.config import validate
from constellation_insights.config.declare import load
from constellation_insights.config.registry import load_registry
from constellation_insights.publishing.weekly_health import operations
from constellation_insights.storage import lake
from constellation_insights.storage.contract import build
from constellation_insights.storage.lake import Lake
from constellation_insights.storage.store import SAMPLES, Atlas, ingest, repository

PAYLOADS = Path(__file__).parent / "payloads/adapters"
END = datetime(2026, 12, 17, 13, tzinfo=UTC)
START = END - timedelta(days=7)
ID = "noaa_goes_housekeeping"


@pytest.fixture(autouse=True)
def empty_lake(monkeypatch, tmp_path):
    monkeypatch.setenv("CONSTELLATION_INSIGHTS_LAKE", str(tmp_path / "lake"))


@pytest.fixture
def goes(monkeypatch):
    """The bucket of GOES-19 with one file of each product, and an empty GOES-18."""
    feed = Feed()
    monkeypatch.setattr(fetch, "HTTPSConnection", feed.connect)
    monkeypatch.setattr(pipeline, "find_spec", lambda _: None)
    objects = {}
    for file in PAYLOADS.glob("OR_*_G19_s2026351120*"):
        product = file.name[3:].partition("_")[0]
        product = product.replace("RadM1-M6C01", "RadM").replace("RadM1-M6C13", "RadM")
        objects[f"{product}/2026/351/12/{file.name}"] = (file.read_bytes(), END)
    assert len(objects) == 6
    feed.bucket("noaa-goes19", objects)
    feed.bucket("noaa-goes18", {})
    yield feed
    feed.close()


def collect():
    result = pipeline.run_once(ID, now=END)
    assert (result.state, result.error, result.rejects) == ("ok", None, ())
    return result


def store(id, rows):
    """Write rows the way the pipeline does. What a row leaves out is missing."""
    owner, short = id.split("/")
    decls = load(pipeline.ROOT)[0].sources[owner].datasets
    blanks = {"int64": 0, "bool": False, "string": ""}
    columns = {}
    for name, column in decls[short].columns.items():
        if column.from_:
            timed = name in ("time", "end") or column.type == "time"
            blank = blanks.get(column.type, np.nan if column.units else "")
            values = [row.get(name, None if timed else blank) for row in rows]
            columns[name] = np.array(values, "datetime64[us]" if timed else object)
    stored, rejects = build(decls[short], columns)
    assert not rejects
    lake.write(owner, {short: stored}, decls, meta={})


def document(end=END, stations=()):
    start = end - timedelta(days=7)
    return operations(Lake(), start, end, load_registry(), list(stations))


def newest(doc, body, instrument=None):
    """{metric: record}, as the page shows them."""
    rows = [r for r in doc["records"] if r["body"] == body]
    rows = [r for r in rows if r.get("instrument") == instrument]
    return {r["metric"]: r for r in sorted(rows, key=lambda r: r["time"])}


def ago(**delta):
    return (END - timedelta(**delta)).replace(tzinfo=None)


def test_the_manifest_has_no_problems():
    problems = [e for e in validate.run(pipeline.ROOT) if ID in e.file]
    assert problems == []


def test_readings_keep_the_value_unit_and_field_of_the_file(goes):
    result = collect()
    data = Lake().read(f"{ID}/readings")
    names = ("value", "unit", "kind", "register", "meaning")
    values = zip(*(data[name].values.tolist() for name in names))
    keys = zip(data["instrument"].values.tolist(), data["metric"].values.tolist())
    rows = {key: (round(value, 3), *rest) for key, (value, *rest) in zip(keys, values)}
    assert len(rows) == len(data["time"]) == 40 and result.added == 40 + 6
    assert set(data["platform"].values.tolist()) == {"GOES-19"}
    detector = rows["EXIS", "EUVS-C detector 1 temperature"]
    assert detector == (-9.393, "degrees_C", "health", "euvsc1AvgTemp", "")
    assert rows["SEISS", "SGPS-X baseplate temperature"][:2] == (267.823, "K")
    assert rows["SEISS", "SGPS+X voltage regulator temperature"][:2] == (283.692, "K")
    # The FITS header has the number and not the unit.
    camera = rows["SUVI", "Camera temperature, sensor 2"]
    assert camera == (-53.175, "degrees_C", "health", "CCD_TMP2", "")
    kappa = rows["ABI", "Reflectance factor kappa, band 1"]
    assert kappa[1:4] == ("(W m-2 um-1)-1", "calibration", "kappa0")
    # Raw counts stay counts, and describe the spacecraft instead of EXIS.
    solar = rows["", "Solar array current, channels 1-4"]
    assert 1700 < solar[0] < 1800 and solar[1] == "counts"
    assert rows["", "Eclipse state"][4] == "no eclipse"
    assert rows["SEISS", "SGPS-X operating mode"][4] == "operational mode"


def test_a_file_is_read_once(goes):
    collect()
    again = collect()
    assert (again.added, again.revised) == (0, 0)
    asked = [path for _, path, _ in goes.asked if path.endswith((".nc", ".fits"))]
    assert len(asked) == len(set(asked)) == 6


def test_the_week_separates_health_from_registers(goes):
    collect()
    doc = document()
    body = newest(doc, "60133")
    assert body["Eclipse state"]["text"] == "No eclipse"
    assert "unit" not in body["Eclipse state"]
    assert body["Solar array current, channels 1-4"]["unit"] == "counts"
    exis = newest(doc, "60133", "EXIS")
    sensor = exis["Sun position sensor temperature"]
    assert (sensor["value"], sensor["unit"]) == (pytest.approx(23.99, abs=0.01), "°C")
    assert "register" not in sensor
    assert exis["XRS integration time"]["register"] == "integration_time"
    assert "XRS circuit board 2 temperature" not in exis
    for code in ("ABI", "EXIS", "SEISS", "SUVI"):
        assert len(newest(doc, "60133", code)) <= 9


def test_hourly_is_the_finest_step():
    reading = {
        "platform": "GOES-19",
        "instrument": "ABI",
        "metric": "Test",
        "unit": "K",
        "kind": "health",
        "register": "test",
        "meaning": "",
    }
    minutes = (190, 130, 125, 70)
    store(
        f"{ID}/readings",
        [reading | {"time": ago(minutes=m), "value": m} for m in minutes],
    )
    assert [r["value"] for r in document()["records"]] == [190, 125, 70]


def test_deliveries_show_the_delay_and_the_silence_of_an_instrument():
    def file(code, hours, delay, platform="GOES-19"):
        time = ago(hours=hours)
        moments = {"time": time, "end": time, "created": time, "received": time}
        return moments | {
            "platform": platform,
            "instrument": code,
            "product": code,
            "object": f"{code}{hours}",
            "latency_s": delay,
            "bytes": 1,
        }

    store(
        "noaa_delivery/granules",
        [
            *(file("ABI", hours, 10) for hours in (2, 3, 4)),
            *(file("ABI", 1, 90), file("ABI", 30, 5000)),
            *(file("MAG", 6, 12), file("MAG", 7, 14)),
            # An instrument the constellation file does not list for this satellite.
            file("ATMS", 1, 10),
        ],
    )
    doc = document()
    abi, mag = (newest(doc, "60133", code) for code in ("ABI", "MAG"))
    assert abi["Delivery delay, median 24 h"]["value"] == 10
    assert abi["Delivery delay, newest file"]["value"] == 90
    assert abi["Time since newest file"]["value"] == 0
    assert mag["Time since newest file"]["value"] == 5
    # The silence is measured at the last delivery, not at the end of the week.
    assert mag["Time since newest file"]["time"] == "2026-12-17T12:00:00Z"
    assert {r.get("instrument") for r in doc["records"]} == {"ABI", "MAG"}


def test_catalog_delays_belong_to_the_instrument_if_there_is_one():
    scene = {"platform": "LANDSAT_9", "latency_s": 7200.0, "lat": 1.0, "lon": 1.0}
    granule = {"platform": "Aqua", "instrument": "MODIS", "product": "MYD14"}
    times = {"time": ago(hours=5), "created": ago(hours=3), "updated": ago(hours=3)}
    before = dict.fromkeys(("time", "created", "updated"), ago(hours=195))
    store(
        "usgs_landsat/scenes",
        [
            scene | times | {"scene": "A"},
            scene | before | {"scene": "B", "platform": "LANDSAT_8"},
        ],
    )
    times = {"time": ago(hours=5), "end": ago(hours=5), "received": ago(hours=2)}
    store(
        "nasa_cmr/granules",
        [granule | times | {"object": "A", "latency_s": 10800.0}],
    )
    doc = document()
    landsat = newest(doc, "49260")["Catalog delay, median 24 h"]
    assert (landsat["value"], landsat["unit"]) == (2, "h")
    aqua = newest(doc, "27424", "MODIS")
    assert aqua["Processing delay, newest file"]["value"] == 3
    # Nothing is known of the hours before the first file, so there is no daily median.
    assert "Processing delay, median 24 h" not in aqua
    # No scene of Landsat 8 this week, and the page can tell.
    silent = newest(doc, "39084")
    assert silent["Time since newest file"]["value"] == 192
    assert "Catalog delay, median 24 h" not in silent


def test_thruster_minutes_cover_one_day():
    def minute(hours, flag):
        # The feed calls the satellite by its number.
        return {"time": ago(hours=hours), "platform": 19, "arcjet_flag": flag}

    rows = [minute(1, True), minute(2, True), minute(3, False), minute(30, True)]
    store("noaa_swpc/magnetometer", rows)
    firing = newest(document(), "60133")["Thruster firing, last 24 h"]
    assert (firing["value"], firing["unit"]) == (2, "min")


def test_the_status_page_is_summed_up_in_words():
    row = {
        "time": datetime(2026, 11, 5),
        "platform": "NOAA-20",
        "status": "PM Primary",
        "instruments": "ATMS red, OMPS - Nadir green, OMPS - Limb not reported, CERES green",
        "subsystems": "GPS yellow, EPS green, TCS green",
    }
    store("noaa_ospo/status", [row])
    doc = document()
    body = newest(doc, "43013")
    assert body["NOAA operational status"]["text"] == "PM Primary"
    assert body["NOAA subsystem status"]["text"] == "GPS yellow, 2 others green"
    # The statement is older than the week and says so.
    assert body["NOAA subsystem status"]["time"] == "2026-11-05T00:00:00Z"
    ozone = newest(doc, "43013", "OMPS")["NOAA instrument status"]["text"]
    assert ozone == "Nadir green, Limb not reported"
    assert newest(doc, "43013", "ATMS")["NOAA instrument status"]["text"] == "Red"


def test_orbits_fall_back_on_older_elements():
    def elements(days, perigee):
        time = ago(days=days)
        row = {"time": time, "platform": "GOES-19", "norad": "60133"}
        return row | {"perigee": perigee, "apogee": 35790.0}

    store("celestrak_gp/elements", [elements(9, 35780.0), elements(10, 35770.0)])
    perigee = "Perigee height, from orbital elements"
    assert newest(document(), "60133")[perigee]["value"] == 35780
    assert len(document()["records"]) == 2


def test_an_airport_counts_hours_since_its_last_report():
    reports = [("KSEA", 1), ("KSEA", 2), ("EFHK", 4), ("SLLP", 1)]
    store(
        "iem_metar/reports",
        [
            {
                "time": ago(hours=h),
                "station": s,
                "temperature": 5.0,
                "lat": 1.0,
                "lon": 2.0,
            }
            for s, h in reports
        ],
    )
    records = document(stations=["KSEA", "EFHK", "IU.ADK"])["records"]
    assert {r["body"]: r["value"] for r in records} == {"KSEA": 0, "EFHK": 3}


def test_an_empty_lake_has_no_document():
    assert document() is None


def test_the_store_accepts_the_document(goes, tmp_path):
    collect()
    doc = document()
    batch = shutil.copytree(SAMPLES, tmp_path / "batch")
    # The bundled batch has no track of the satellites added since.
    tracks = json.loads((batch / "orbits.json").read_text())["satellites"]
    fleet = {s["id"]: set(s["instruments"]) for s in tracks}
    doc["records"] = [
        r
        for r in doc["records"]
        if r.get("instrument") is None or r["instrument"] in fleet[r["body"]]
    ]
    (batch / "operations.json").write_text(json.dumps(doc))
    repo = repository(tmp_path / "atlas")
    atlas = Atlas(repo, ingest(repo, batch))
    assert atlas.health("60133").sizes["obs"] == 6
    registers = atlas.calibration("60133", "ABI")["register"].values.tolist()
    assert {"kappa0", "planck_fk1"} <= set(registers)
