"""A week of routine METAR temperatures from Iowa State's IEM archive."""

import csv
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from common import fetch, record, sample

# Fixed sites make repeat observations comparable across refreshes.
# fmt: off
AIRPORTS = (
    "PANC", "PABR", "CYVR", "CYYC", "CYWG", "CYYZ", "CYHZ", "CYFB", "CYZF", "BGSF",
    "KSEA", "KSFO", "KLAX", "KPHX", "KDEN", "KDFW", "KMCI", "KORD", "KMSP", "KIAH",
    "KMIA", "KATL", "KJFK", "KBOS", "KMEM", "MMMX", "MMUN", "MUHA", "TJSJ", "MROC",
    "SKBO", "SEQM", "SPJC", "SVMI", "SBEG", "SBBR", "SBGR", "SBRF", "SBBE", "SLLP",
    "SAEZ", "SCEL", "SAWH", "SCCI", "SYCJ", "SUMU", "SGAS", "LPPT", "LPAZ", "BIKF",
    "EGLL", "EIDW", "LEMD", "LFPG", "EHAM", "EDDF", "LIRF", "LGAV", "ESSA", "EFHK",
    "ENTC", "EPWA", "LROP", "LTFM", "UUEE", "ULLI", "UWWW", "USSS", "UIII", "UHWW",
    "LLBG", "OERK", "OTHH", "OMDB", "OIIE", "OOMS", "HECA", "DTTA", "DAAG", "GMMN",
    "GOBD", "DGAA", "DNMM", "DIAP", "DXXX", "FYWH", "FAOR", "FACT", "FQMA", "FIMP",
    "HAAB", "HKJK", "HTDA", "HUEN", "OPLA", "OPKC", "VIDP", "VABB", "VOMM", "VECC",
    "VNKT", "VGHS", "VCBI", "VTBS", "VVNB", "VHHH", "ZBAA", "ZSPD", "RKSI", "RJTT",
    "WSSS", "WMKK", "WIII", "RPLL", "PGUM", "AYPY", "YPDN", "YBBN", "YSSY", "YPPH",
    "YMML", "YPAD", "NZAA", "NZCH", "NFFN", "PHNL", "PHTO", "NSTU", "NTAA", "PKMJ",
    "UEEE", "UNNT", "UAAA", "ZMCK", "ZUUU", "VRMM", "GCLP", "GVAC", "SCIP", "SAWB",
)
# fmt: on
IEM = "https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py"


def weather(end):
    start = end - timedelta(days=7)
    params = {
        "station": AIRPORTS,
        "data": "tmpc",
        "sts": start.strftime("%Y-%m-%dT%H:%MZ"),
        # IEM excludes the end time. Include reports exactly at the cutoff.
        "ets": (end + timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%MZ"),
        "tz": "Etc/UTC",
        "format": "onlycomma",
        "latlon": "yes",
        "report_type": 3,
    }
    content = fetch(f"{IEM}?{urlencode(params, doseq=True)}")
    reports = {}
    for row in csv.DictReader(content.decode().splitlines()):
        time = datetime.fromisoformat(row["valid"]).replace(tzinfo=UTC)
        if not start < time <= end or row["tmpc"] in {"", "M"}:
            continue
        lat, lon, temp = float(row["lat"]), float(row["lon"]), float(row["tmpc"])
        if not (-90 <= lat <= 90 and -180 <= lon <= 180 and -90 <= temp <= 60):
            continue
        station = row["station"]
        # IEM omits the ICAO prefix at sites in the contiguous United States.
        if len(station) == 3 and "K" + station in AIRPORTS:
            station = "K" + station
        slot = (end - time) // timedelta(hours=3)
        key = station, slot
        point = record(time, temp, station, lat, lon)
        if key not in reports or point["time"] > reports[key]["time"]:
            reports[key] = point
    return sample(
        "Surface weather",
        "Iowa State IEM",
        "https://mesonet.agron.iastate.edu/request/download.phtml",
        "Airport METAR air temperatures over seven days. Latest routine report "
        "per station in each three-hour interval where available.",
        "Air temperature",
        "°C",
        reports.values(),
    )
