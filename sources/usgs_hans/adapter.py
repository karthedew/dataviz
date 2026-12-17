# /// script
# requires-python = ">=3.14"
# dependencies = []
# ///
"""Link USGS volcano notices to the volcanoes they cover.

Three rounds: the volcano list, the recent notices, then the sections of each notice
that is not stored yet. `set` carries the volcano list to the last round.
"""

import json
import re
import unicodedata
from datetime import timedelta
from html import unescape
from textwrap import shorten

import numpy as np

API = "https://volcanoes.usgs.gov/hans-public/api/"
RECENT = API + "notice/getRecentNotices"  # about a month
PARTS = API + "notice/getNoticeParts/"
VOLCANO = (
    *("vnum", "volcano_cd", "volcano_name", "obs_abbr"),
    *("latitude", "longitude", "elevation_meters"),
)
# As far back as the pipeline shows an adapter what is stored.
KNOWN = timedelta(days=7)


def decode(path, meta):
    if meta["url"] == RECENT:
        return {}
    found = json.loads(path.read_text(encoding="utf-8"))
    if meta["url"].startswith(PARTS):
        return {"notices": _notice(found, meta["set"])}
    names = ("vnum", "volcano_name", "region", "volcano_url", "nvews_threat")
    day = meta["end"].replace(tzinfo=None)
    return {
        "volcanoes": {
            **{name: [row[name] or "" for row in found] for name in names},
            **{name: [row[name] for row in found] for name in VOLCANO[4:]},
            "observatory": [row["obs_abbr"].upper() for row in found],
            "time": np.full(len(found), np.datetime64(day, "D")),
        }
    }


def follow(path, meta):
    if meta["url"].startswith(PARTS):
        return []
    found = json.loads(path.read_text(encoding="utf-8"))
    if meta["url"] != RECENT:
        volcanoes = [{name: row[name] for name in VOLCANO} for row in found]
        return [{"url": RECENT, "set": {"volcanoes": json.dumps(volcanoes)}}]
    known = set(meta["context"]["usgs_hans/notices"].get("notice", ()))
    since = (meta["end"] - KNOWN).timestamp() if known else 0
    return [
        {
            "url": PARTS + row["notice_identifier"],
            "set": {
                "type": row["notice_type_title"],
                "observatory": row["obs_abbr"].upper(),
            },
        }
        for row in found
        if row["notice_identifier"] not in known and row["sent_unixtime"] >= since
    ]


def _notice(notice, fixed):
    covered = {}
    volcanoes = json.loads(fixed["volcanoes"])
    for scope, volcano, section in _coverage(notice, volcanoes):
        # A section about one volcano says more than a mention in a regional one.
        covered.setdefault(volcano.get("vnum", ""), (scope, volcano, section))
    rows = [
        {
            "vnum": number,
            "volcano": volcano.get("volcano_name", ""),
            "lat": volcano.get("latitude", np.nan),
            "lon": volcano.get("longitude", np.nan),
            "elevation": volcano.get("elevation_meters", np.nan),
            "scope": scope,
            "alert": section["alert_level"].replace("UNASSIGNED", ""),
            "color": section["color_code"].replace("UNASSIGNED", ""),
            "summary": shorten(
                _plain(section["synopsis"] or section["summary"]), 225, placeholder="…"
            ),
            "time": np.datetime64(notice["sent_utc"], "us"),
            "notice": notice["notice_identifier"],
            "title": f"{fixed['observatory']} · {fixed['type']}",
            "url": notice["notice_url"],
        }
        for number, (scope, volcano, section) in covered.items()
    ]
    return {name: np.array([row[name] for row in rows]) for name in rows[0]}


def _coverage(notice, volcanoes):
    """Yield (scope, volcano, section), the volcanoes with their own section first."""
    by_code = {volcano["volcano_cd"]: volcano for volcano in volcanoes}
    regional = []
    for section in notice["sections"]:
        if volcano := by_code.get(section["volcano_cd"]):
            yield "site", volcano, section
        else:
            regional.append(section)
    named = False
    for section in regional:
        text = _ascii(_plain(section["summary"]))
        for volcano in volcanoes:
            if volcano["obs_abbr"] == notice["obs_abbr"] and _mentions(text, volcano):
                named = True
                yield "regional", volcano, section
    if len(regional) == len(notice["sections"]) and not named:
        # Without a row the notice would be missing from every count.
        yield "observatory", {}, regional[0]


def _mentions(text, volcano):
    # Notices write "Long Valley" for Long Valley Caldera.
    name = re.sub(
        r" (caldera|volcano)$", "", volcano["volcano_name"], flags=re.IGNORECASE
    )
    return re.search(rf"\b{re.escape(_ascii(name))}\b", text, re.IGNORECASE)


def _ascii(text):
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


def _plain(text):
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", text or "")).split())
