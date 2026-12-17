"""Refresh seven days of USGS HANS publications for the volcano atlas."""

import argparse
import json
import re
import unicodedata
from datetime import UTC, datetime, timedelta
from html import unescape
from pathlib import Path
from textwrap import shorten
from urllib.request import Request, urlopen

if __package__:
    from .common import fetch
else:
    from common import fetch


HANS = "https://volcanoes.usgs.gov/hans-public/"
CATALOG = HANS + "api/volcano/getUSVolcanoes"
OUTPUT = Path(__file__).resolve().parents[2] / "data" / "volcanoes.json"
# Global Volcano Program numbers are stable even if HANS display names change.
SITES = {
    "332010": "kilauea",
    "332020": "mauna-loa",
    "311120": "great-sitkin",
    "321050": "mount-st-helens",
    "321030": "mount-rainier",
    "323080": "lassen",
    "323822": "long-valley",
}
TYPES = {
    "DU": "Daily Update",
    "WU": "Weekly Update",
    "MU": "Monthly Update",
    "SR": "Status Report",
    "IS": "Information Statement",
    "VAN": "Volcano Activity Notice",
}


def catalog(rows):
    by_number = {str(row["vnum"]): row for row in rows}
    sites = []
    for number, slug in SITES.items():
        row = by_number[number]
        url = row["volcano_url"]
        if slug == "great-sitkin":
            # AVO's current link in the catalog description replaces its legacy PHP page.
            url = "https://avo.alaska.edu/volcano/great-sitkin"
        sites.append(
            {
                "id": slug,
                "name": "Kīlauea" if slug == "kilauea" else row["volcano_name"],
                "region": row["region"].replace("Hawaii", "Hawaiʻi"),
                "lat": row["latitude"],
                "lon": row["longitude"],
                "url": url,
                "vnum": number,
                "observatory": row["obs_abbr"].upper(),
                "elevation_m": row["elevation_meters"],
                "code": row["volcano_cd"],
            }
        )
    return sites


def search(start, end):
    """Page through the archive, including publications older than the rolling feed."""
    query = {
        "obsAbbr": "",
        "noticeTypeCd": "",
        "volcCd": "",
        "startUnixtime": int(start.timestamp()),
        "endUnixtime": int(end.timestamp()),
        "searchText": "",
        "pageIndex": 0,
    }
    received = 0
    while True:
        request = Request(
            HANS + "api/search/search",
            data=json.dumps(query).encode(),
            headers={
                "User-Agent": "dataviz-science-notebooks/0.1",
                "Content-Type": "application/json",
            },
        )
        with urlopen(request, timeout=45) as response:
            page = json.load(response)
        rows = page["noticeData"]
        yield from rows
        received += len(rows)
        if received >= page["noticeTotal"]:
            return
        if not rows:
            raise ValueError("Incomplete HANS archive response")
        query["pageIndex"] += 1


def plain(text):
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", text or "")).split())


def covers(section, site):
    """Match a site's own section or an explicit mention in a regional bulletin."""
    code = section["volcano_cd"]
    if code:
        if code == site["code"]:
            return "site"
        if code != "cas":
            return None
    text = plain(section.get("summary"))
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    name = {"long-valley": "Long Valley", "kilauea": "Kilauea"}.get(
        site["id"], site["name"]
    )
    if re.search(r"\b" + re.escape(name) + r"\b", text, re.IGNORECASE):
        return "regional"
    return None


def iso(time):
    return time.isoformat(timespec="seconds").replace("+00:00", "Z")


def reports(start, end, sites, reviewed):
    published = set()
    for row in search(start, end):
        sent = datetime.fromtimestamp(row["sentUnixtime"], UTC)
        identifier = row["noticeIdentifier"]
        if not start <= sent < end or identifier in published:
            continue
        # HANS may also return a VONA aviation copy under the same identifier.
        if not row["permLink"].startswith(HANS + "notice/"):
            continue
        candidates = [s for s in sites if s["observatory"] == row["obsAbbr"].upper()]
        if not candidates:
            continue
        published.add(identifier)
        parts = json.loads(fetch(HANS + "api/notice/getNoticeParts/" + identifier))
        if parts["notice_identifier"] != identifier:
            raise ValueError("Mismatched HANS notice identifier")
        kind = TYPES.get(row["noticeTypeCd"], row["noticeTypeCd"])
        for site in candidates:
            for part in parts["sections"]:
                scope = covers(part, site)
                if not scope:
                    continue
                lead = plain(
                    part.get("synopsis")
                    or part.get("synopsis_complete")
                    or part["summary"]
                )
                report = {
                    "volcano": site["id"],
                    "time": iso(sent),
                    "type": kind,
                    "title": f"{site['observatory']} · {kind}",
                    "summary": shorten(lead, width=225, placeholder="…"),
                    "url": row["permLink"],
                    "notice_id": identifier,
                    "scope": scope,
                    "alert": part["alert_level"],
                    "color": part["color_code"],
                }
                for key in ("alert", "color"):
                    if report[key] == "UNASSIGNED":
                        report[key] = None
                # Keep locally reviewed headlines and summaries only for the same
                # site and published notice. All other fields come from HANS.
                if copy := reviewed.get((site["id"], identifier)):
                    report.update(
                        title=copy["title"], summary=copy["summary"], reviewed=True
                    )
                yield report
                break


def volcanoes(end, reviewed=()):
    if end.tzinfo is None:
        raise ValueError("Use an offset-aware --end")
    end = end.astimezone(UTC)
    start = end - timedelta(days=7)
    sites = catalog(json.loads(fetch(CATALOG)))
    copy = {(r["volcano"], r["notice_id"]): r for r in reviewed if r.get("reviewed")}
    rows = sorted(
        reports(start, end, sites, copy), key=lambda r: (r["time"], r["volcano"])
    )
    if not rows or any(not row["summary"] for row in rows):
        raise ValueError("No complete HANS reports for the selected sites")
    return {
        "start": iso(start),
        "end": iso(end),
        "source_url": HANS,
        "catalog_url": CATALOG,
        "description": (
            "USGS observatory notices by publication time in UTC. A notice can cover "
            "multiple volcanoes. Updates include routine monitoring and do not count eruptions."
        ),
        "volcanoes": sites,
        "reports": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--end", type=datetime.fromisoformat, help="UTC cutoff, exclusive"
    )
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    end = args.end or datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    reviewed = (
        json.loads(OUTPUT.read_text(encoding="utf-8"))["reports"]
        if OUTPUT.exists()
        else []
    )
    data = volcanoes(end, reviewed)
    text = json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix(".json.tmp")
    temporary.write_text(text + "\n", encoding="utf-8")
    temporary.replace(args.output)
    count = len({row["notice_id"] for row in data["reports"]})
    print(
        f"{count} USGS notices for {len(data['volcanoes'])} sites saved to {args.output}"
    )


if __name__ == "__main__":
    main()
