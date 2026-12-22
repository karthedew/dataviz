"""Flares, sunspot groups and X-ray flux from one publication.

A flare's sunspot group is the report its own
record names. It is never guessed from a time or a distance on the disk.
"""

import hashlib
import json
import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from constellation_insights.science import solar as solar_models
from notebooks.shared import publication
from notebooks.shared.window import interval as interval  # noqa: PLC0414

ROOT = Path(__file__).resolve().parents[3]
GROUP = [
    "id",
    "NOAA region",
    "Sunspot report",
    "Location",
    "Sunspots",
    "Spot area (µHem)",
    "Magnetic class",
    "Spot class",
]
# How each flare's position was reported, in the words of the weekly solar disk.
POSITIONS = {
    "event": "Flare position",
    "optical": "Optical flare",
    "region": "Region center, as a proxy",
}


@dataclass(frozen=True)
class Sample:
    flares: pd.DataFrame  # the event catalog, newest first
    regions: pd.DataFrame  # daily sunspot reports
    flux: pd.DataFrame  # GOES XRS 0.1-0.8 nm, time and value in µW/m²
    instrument: str  # the satellite and instrument that measured the flux
    revision: str  # changes whenever the flare catalog changes
    forecast: dict  # issue-dated NOAA forecast
    kp: dict | None  # measured Kp and both published forecast products
    start: datetime
    end: datetime
    coverage: list | None = None
    wind: dict | None = None


def _times(rows, *columns):
    for column in columns:
        rows[column] = pd.to_datetime(rows[column], utc=True, format="ISO8601")
    return rows


def load(root=ROOT) -> Sample:
    """A publication can hold XRS flux even when no flare catalog is available."""
    if (atlas := publication.atlas()) is not None:
        return _published(atlas)
    raw = (root / "data/solar_events.json").read_bytes()
    document = json.loads(raw)
    # Use the same validated products as the original dashboard. Only the seven
    # daily cards combine the short forecast and outlook; the timeline keeps the
    # measured intervals, short forecast intervals and full outlook separate.
    document["geomagnetic"] = json.loads((root / "data/kp.json").read_bytes())
    kp_tables = {
        group.split("/")[1]: solar_models.dataset(group, json.loads(payload))
        for group, payload in solar_models.payloads(document).items()
        if group.startswith("solar/kp")
    }
    flares = _times(pd.DataFrame(document["events"]), "start", "peak", "end")
    flares = flares.sort_values("peak", ascending=False, ignore_index=True)
    regions = _times(pd.DataFrame(document["regions"]), "time")
    xrs = json.loads((root / "data/samples/space_weather.json").read_bytes())
    records = pd.DataFrame(xrs["records"])
    flux = _times(records[["time", "value"]], "time")
    instrument = ", ".join(sorted(records["label"].unique()))
    revision = hashlib.sha256(raw).hexdigest()[:12]
    return Sample(
        flares,
        regions,
        flux,
        instrument,
        revision,
        document.get("forecast", {}),
        solar_models.kp_model(kp_tables),
        pd.Timestamp(document["start"]).to_pydatetime(),
        pd.Timestamp(document["end"]).to_pydatetime(),
    )


def _published(atlas):
    data = atlas.solar() or {}
    catalog = solar_models.disk_model(data) if data else {}
    if data:
        flares = data["flares"].to_dataframe().reset_index(drop=True).replace("", None)
        regions = (
            data["regions"].to_dataframe().reset_index(drop=True).replace("", None)
        )
        start, end = (pd.Timestamp(catalog[k]) for k in ("start", "end"))
        coverage = catalog.get(
            "coverage", [[int(start.timestamp() * 1000), int(end.timestamp() * 1000)]]
        )
    else:
        # There is still a replay clock and a flux trace. Preserve an empty
        # schema for the linked catalog and mark coverage unknown throughout.
        flares = pd.DataFrame(
            columns=[
                "id",
                "start",
                "peak",
                "end",
                "class",
                "observatory",
                "region",
                "region_time",
                "position_source",
                "location",
                "lat",
                "lon",
            ]
        )
        regions = pd.DataFrame(columns=["id", "time"])
        end = pd.Timestamp(atlas.publication["end"])
        start, coverage = end - timedelta(days=7), []
    _times(flares, "start", "peak", "end", "region_time")
    _times(regions, "time")
    xrs = atlas.study("space_weather").to_dataframe().reset_index(drop=True)
    return Sample(
        flares.sort_values("peak", ascending=False, ignore_index=True),
        regions,
        _times(xrs[["time", "value"]].copy(), "time"),
        ", ".join(sorted(xrs.label.unique())) or "GOES XRS",
        atlas.snapshot,
        catalog.get("forecast", {}),
        solar_models.kp_model(data) if "kp" in data else None,
        start.to_pydatetime(),
        end.to_pydatetime(),
        coverage,
        atlas.solar_wind(),
    )


def within(sample, start, end) -> Sample:
    """Flares that peak in the range, and the flux measured in it.

    Sunspot reports stay whole, because a flare can name the report of the next day.
    """
    peak, time = sample.flares["peak"], sample.flux["time"]
    kp, bulletin = sample.kp, sample.forecast
    # A weekly publication holds its latest bulletins only. Earlier cutoffs
    # can show completed Kp intervals, but cannot recreate the forecast then.
    if sample.coverage is not None and end < sample.end:
        bulletin = {}
        if kp is not None:
            kp = {
                "start": start.isoformat(),
                "end": end.isoformat(),
                "observed": [
                    row
                    for row in kp["observed"]
                    if start <= pd.Timestamp(row["time"]) <= end - timedelta(hours=3)
                ],
                "days": [],
            }
    return replace(
        sample,
        flares=sample.flares[(peak >= start) & (peak < end)].reset_index(drop=True),
        flux=sample.flux[(time >= start) & (time < end)].reset_index(drop=True),
        forecast=bulletin,
        kp=kp,
        start=start,
        end=end,
    )


def replay(sample):
    """The selected interval and dated records for the schematic solar replay."""
    events = sample.flares[
        ["id", "peak", "class", "region", "lat", "lon", "position_source"]
    ].copy()
    events["peak"] = events.peak.map(lambda t: t.isoformat())
    regions = sample.regions.copy()
    regions["time"] = regions.time.map(lambda t: t.isoformat())
    # JSON keeps missing positions missing: an unlocated flare cannot gain a dot.
    return {
        "start": sample.start.isoformat(),
        "end": sample.end.isoformat(),
        "events": json.loads(events.to_json(orient="records", date_format="iso")),
        "regions": json.loads(regions.to_json(orient="records", date_format="iso")),
    }


def forecast(sample):
    """The original seven daily Kp cards, with dated flare probabilities."""
    from constellation_insights import ui

    return ui.space_weather_forecast(sample.kp, sample.forecast)


def geomagnetic(sample):
    """Measured Kp, the short forecast and the complete 27-day outlook."""
    from constellation_insights import ui

    return ui.planetary_kp(sample.kp)


def catalog(flares) -> pd.DataFrame:
    """What the disk, the catalog and the X-ray markers share, one row per flare.

    ``peak`` stays a time for the markers and the filter. The other columns are
    the catalog's, short enough for a narrow screen.
    """
    return pd.DataFrame(
        {
            "id": flares["id"],
            "peak": flares["peak"],
            "lat": flares["lat"],
            "lon": flares["lon"],
            "Peak (UTC)": flares["peak"].dt.strftime("%d %b %H:%M"),
            "Class": flares["class"],
            "Region": flares["region"],
            "Position": flares["location"],
        }
    )


def described(flares) -> pd.DataFrame:
    """The reported fields of each flare, with readable names."""
    observatory = flares["observatory"].str.replace(r"^G(\d+)$", r"GOES-\1", regex=True)
    minutes = (flares["end"] - flares["start"]).dt.total_seconds() // 60
    return pd.DataFrame(
        {
            "id": flares["id"],
            "Class": flares["class"],
            "Peak": flares["peak"],
            "Duration": minutes.map(lambda m: f"{m:.0f} min", na_action="ignore"),
            "Position": flares["location"].fillna("Not reported"),
            "Position from": flares["position_source"].map(POSITIONS),
            "Observatory": observatory,
        }
    )


def sunspot_groups(flares, regions) -> pd.DataFrame:
    """The sunspot report each flare names, by region ID and report time.

    A flare without a region (missing or blank), or whose report is not in the
    data, says so.
    """
    reports = {(r["id"], r["time"]): r for r in regions.to_dict("records")}
    rows = []
    for flare in flares.to_dict("records"):
        region, when = flare["region"], flare["region_time"]
        found = {}
        if pd.isna(region) or not str(region).strip():
            region, note = "Not reported", "The flare has no reported sunspot group"
        elif pd.isna(when) or (region, pd.Timestamp(when)) not in reports:
            note = f"No report of region {region} for this flare in the data"
        else:
            found = reports[region, pd.Timestamp(when)]
            note = found["time"]
        rows.append(
            {
                "id": flare["id"],
                "NOAA region": region,
                "Sunspot report": note,
                "Location": found.get("location"),
                "Sunspots": found.get("spots"),
                "Spot area (µHem)": found.get("area"),
                "Magnetic class": found.get("magnetic"),
                "Spot class": found.get("classification"),
            }
        )
    # Object columns keep whole numbers whole next to missing values.
    return pd.DataFrame(rows, columns=GROUP, dtype=object)


def _utc(value):
    """A compact, explicit UTC date, without pandas' seconds and zone suffix."""
    if pd.isna(value):
        return "Time not reported"
    return pd.Timestamp(value).tz_convert("UTC").strftime("%d %b %Y · %H:%M UTC")


def _position(value):
    if pd.isna(value) or not str(value).strip():
        return "Not reported"
    match = re.fullmatch(r"([NS])(\d+)([EW])(\d+)", str(value))
    if not match:
        return str(value)
    ns, lat, ew, lon = match.groups()
    return f"{int(lat)}° {'north' if ns == 'N' else 'south'} · {int(lon)}° {'east' if ew == 'E' else 'west'}"


# Definitions: NOAA SWPC's Space Weather Glossary and the Royal Observatory of
# Belgium's classification guide. These describe morphology, not flare likelihood.
# https://www.spaceweather.gov/content/space-weather-glossary
# https://www.sidc.be/educational/classification.php
_MAGNETIC = {
    "A": "Alpha: one magnetic polarity.",
    "B": "Beta: positive and negative magnetic polarities, clearly separated.",
    "BG": "Beta-gamma: two magnetic polarities mixed too closely for a single dividing line.",
}
_GROUP_SHAPE = {
    "A": "Small group of one magnetic polarity, with no lighter rims around the spots.",
    "B": "Two-polarity group with no lighter rims around the spots.",
    "C": "Two-polarity group with a lighter rim around a spot at one end.",
    "D": "Lighter rims around spots at both ends; group spans up to 10° of longitude.",
    "E": "Lighter rims at both ends; group spans 10–15° of longitude.",
    "F": "Lighter rims at both ends; group spans more than 15° of longitude.",
    "H": "One-polarity group with a lighter rim around its main spot.",
}
_LARGEST_SPOT = {
    "x": "",
    "r": "The largest spot's rim is incomplete.",
    "s": "The largest rim is small and roughly symmetric.",
    "a": "The largest rim is small and asymmetric.",
    "h": "The largest rim is large and roughly symmetric.",
    "k": "The largest rim is large and asymmetric.",
}
_SPOT_DISTRIBUTION = {
    "x": "",
    "o": "Few or no small spots lie between the ends.",
    "i": "Many interior spots, without mature rims.",
    "c": "Many interior spots; at least one has a mature rim.",
}


def _appearance(code):
    if pd.isna(code) or not str(code).strip():
        return "Not reported"
    if (
        len(code) != 3
        or code[0] not in _GROUP_SHAPE
        or code[1] not in _LARGEST_SPOT
        or code[2] not in _SPOT_DISTRIBUTION
    ):
        return "Classification not decoded; see report details."
    return " ".join(
        part
        for part in (
            _GROUP_SHAPE[code[0]],
            _LARGEST_SPOT[code[1]],
            _SPOT_DISTRIBUTION[code[2]],
        )
        if part
    )


def flare_details(flares, *, selection):
    """A selected flare's time, duration and reported position in reading order."""
    from constellation_insights import ui

    rows = described(flares)
    rows["Title"] = rows["Class"]
    rows["When"] = rows["Peak"].map(
        lambda value: (
            _utc(value).replace(f" {pd.Timestamp(value).year}", "")
            if not pd.isna(value)
            else "Time not reported"
        )
    )
    minutes = (flares["end"] - flares["start"]).dt.total_seconds() // 60

    def duration(value):
        if pd.isna(value):
            return "Duration not reported"
        hours, minutes = divmod(int(value), 60)
        return " ".join(
            part
            for part in (
                f"{hours} h" if hours else "",
                f"{minutes} min" if minutes or not hours else "",
            )
            if part
        )

    rows["Summary"] = "flare"
    rows["Reported duration"] = rows["Duration"]
    rows["Duration"] = minutes.map(duration)
    rows["Position on Sun"] = rows["Position"].map(_position)
    rows["Location source"] = (
        rows["Position from"]
        .map(
            {
                "Flare position": "Coordinates reported for this flare.",
                "Optical flare": "Coordinates from an optical observation of this flare.",
                "Region center, as a proxy": "Exact flare coordinates were unavailable; this estimate uses the sunspot group's center.",
            }
        )
        .fillna("Location source not reported.")
    )
    rows["Location"] = [
        f"{position} (region center)"
        if source == "Region center, as a proxy"
        else position
        for position, source in zip(
            rows["Position on Sun"], rows["Position from"], strict=True
        )
    ]
    return ui.details(
        rows,
        selection=selection,
        title="Title",
        subtitle="When",
        summary="Summary",
        columns=["Location", "Duration"],
        secondary=[
            "Class",
            "Peak",
            "Reported duration",
            "Position",
            "Position from",
            "Observatory",
            "Location source",
        ],
        layout="compact",
    )


def sunspot_details(flares, regions, *, selection):
    """Plain descriptions lead; original report fields remain available below."""
    from constellation_insights import ui

    rows = sunspot_groups(flares, regions)
    rows["Title"] = rows["NOAA region"].map(
        lambda value: (
            "Sunspot group not reported"
            if value == "Not reported"
            else f"NOAA region {value}"
        )
    )
    rows["When"] = rows["Sunspot report"].map(
        lambda value: (
            f"Report · {_utc(value)}"
            if isinstance(value, pd.Timestamp)
            else "No matching daily report"
        )
    )

    rows["Position on Sun"] = rows["Location"].map(_position)
    rows["Magnetic field"] = rows["Magnetic class"].map(
        lambda code: (
            "Not reported"
            if pd.isna(code) or not str(code).strip()
            else _MAGNETIC.get(code, "Classification not decoded; see report details.")
        )
    )
    rows["Appearance"] = rows["Spot class"].map(_appearance)
    rows["Spot area"] = rows["Spot area (µHem)"].map(
        lambda value: "Not reported" if pd.isna(value) else f"{value:g} µHem"
    )
    rows["Magnetic code"] = rows["Magnetic class"]
    rows["Spot code"] = rows["Spot class"]
    rows["Magnetic class"] = (
        rows["Magnetic code"]
        .map({"A": "Alpha", "B": "Beta", "BG": "Beta-gamma"})
        .fillna("See report")
    )
    rows.loc[rows["Magnetic code"].isna(), "Magnetic class"] = "Not reported"
    shapes = {
        "A": "Small, single polarity",
        "B": "Two-polarity, no rims",
        "C": "Rim at one end",
        "D": "Two-ended",
        "E": "Two-ended, 10–15°",
        "F": "Two-ended, >15°",
        "H": "Single polarity, rim",
    }

    def shape(code):
        if pd.isna(code) or not str(code).strip():
            return "Not reported"
        if (
            len(code) != 3
            or code[0] not in shapes
            or _appearance(code).startswith("Classification")
        ):
            return "See report"
        label = shapes[code[0]]
        return f"{label}, open" if code[0] == "D" and code[2] == "o" else label

    rows["Spot class"] = rows["Spot code"].map(shape)
    rows["Reading the units"] = (
        "µHem means one millionth of a solar hemisphere. Lighter spot rims are called penumbrae."
    )
    rows["Coordinate reference"] = (
        "North/south from the solar equator; east/west from the central meridian seen from Earth."
    )
    return ui.details(
        rows,
        selection=selection,
        title="Title",
        subtitle="When",
        columns=["Sunspots", "Spot area", "Magnetic class", "Spot class"],
        secondary=[
            "NOAA region",
            "Sunspot report",
            "Location",
            "Position on Sun",
            "Spot area (µHem)",
            "Magnetic code",
            "Spot code",
            "Magnetic field",
            "Appearance",
            "Reading the units",
            "Coordinate reference",
        ],
        layout="compact",
    )
