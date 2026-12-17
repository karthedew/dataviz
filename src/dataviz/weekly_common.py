"""What the parts of a weekly batch share."""

import json
from datetime import UTC, datetime, timedelta

import numpy as np
import xarray as xr

from .lake import Lake, NotCollected

# One satellite, so that two overpasses of a fire are not mixed. Low confidence is left
# out, and a detection without power says nothing.
FIRES = [
    ("platform", "==", "NOAA-20"),
    ("confidence", "in", ["nominal", "high"]),
    ("frp", ">", 0),
]
# Feeds never end on the dot. Only a longer silence is worth a sentence.
SILENCE = timedelta(hours=6)

GOOD = [("quality", "==", 0), ("energy", ">", 0)]
# Degrees around a faulty pixel. Its place drifts by 0.02 in the course of a day.
PIXEL = 0.05


def load(lake: Lake, id: str, **options) -> xr.Dataset | None:
    """Rows of a dataset, or None when it was never collected."""
    try:
        return lake.read(id, **options)
    except NotCollected:
        return None


def naive(time: datetime) -> datetime:
    """The lake stores UTC without saying so."""
    return time.astimezone(UTC).replace(tzinfo=None) if time.tzinfo else time


def spoken(time: datetime) -> str:
    return f"{time.day} {time:%B %Y} at {time:%H:%M} UTC"


def read_until(lake: Lake, source: str, end: datetime) -> datetime:
    """How far a week is known from a feed that repeats its past, such as a list of
    events. Its rows cannot tell, because a quiet day has none either."""
    path = lake.path / "status.json"
    if not path.exists():
        return end
    state = json.loads(path.read_text(encoding="utf-8"))["sources"].get(source, {})
    if "last_success" not in state:
        return end
    last = datetime.fromisoformat(state["last_success"])
    return last.replace(microsecond=0) if end - last > SILENCE else end


def faulty_pixels(lake: Lake, platform: str, start, end) -> np.ndarray:
    """Places, as rows of latitude and longitude, where a GLM pixel flashes by itself.

    NOAA marks these flashes as good. They give themselves away by what no storm does:
    in three hours or more, nearly all flashes within half a degree share one point.
    """
    where = [("platform", "==", platform), *GOOD]
    options = {"start": start, "end": end, "where": where, "columns": ["lat", "lon"]}
    flashes = load(lake, "noaa_glm/flashes", **options)
    if flashes is None or not flashes.sizes["obs"]:
        return np.zeros((0, 2))
    hour = flashes.time.values.astype("datetime64[h]").astype("int64")
    spots = np.column_stack((flashes.lat.values, flashes.lon.values))
    order = np.lexsort((spots[:, 0], hour))
    hour, spots = hour[order], spots[order]
    # A point may lie on the corner of four small cells. The fullest of them then still
    # holds about a quarter of the flashes in the half degree around it.
    cells = np.column_stack((hour, np.floor(spots / PIXEL).astype("int64")))
    small, counts = np.unique(cells, axis=0, return_counts=True)
    large = np.column_stack((small[:, 0], small[:, 1:] // round(0.5 / PIXEL)))
    _, which = np.unique(large, axis=0, return_inverse=True)
    totals = np.bincount(which, counts)[which]
    candidates = small[(counts >= 5) & (counts >= 0.23 * totals)]
    found = []
    for at, lat, lon in candidates:
        # The rows of one hour are sorted by latitude.
        first, last = np.searchsorted(hour, [at, at + 1])
        south, north = np.searchsorted(
            spots[first:last, 0], [lat * PIXEL - 0.5, (lat + 1) * PIXEL + 0.5]
        )
        near = spots[first + south : first + north]
        near = near[np.abs(near[:, 1] - (lon + 0.5) * PIXEL) <= 0.5]
        point = np.median(near, axis=0)
        close = np.abs(near - point).max(axis=1) <= 0.01
        if len(near) >= 20 and close.mean() >= 0.95:
            found.append((at, *point))
    places = []
    for _, *point in found:
        same = {at for at, *other in found if _is_close(point, other)}
        if len(same) >= 3 and not any(_is_close(point, other) for other in places):
            places.append(point)
    return np.array(places).reshape(-1, 2)


def _is_close(one, other) -> bool:
    return bool(np.abs(np.subtract(one, other)).max() <= PIXEL)


def is_real(lat: np.ndarray, lon: np.ndarray, pixels: np.ndarray) -> np.ndarray:
    """Which flashes do not come from one of these pixels."""
    real = np.ones(len(lat), dtype=bool)
    for at in pixels:
        real &= (np.abs(lat - at[0]) > PIXEL) | (np.abs(lon - at[1]) > PIXEL)
    return real


def fault_note(pixels: dict[str, np.ndarray]) -> str:
    """Say which places were left out, by satellite."""
    places = [
        f"{spoken_place(*at)} ({platform})"
        for platform, found in pixels.items()
        for at in found
    ]
    if not places:
        return ""
    return (
        f" Flashes at {' and '.join(places)} are left out. They repeat at one point "
        "hour after hour, which is a detector fault and no storm."
    )


def spoken_place(lat: float, lon: float) -> str:
    north, east = "S" if lat < 0 else "N", "W" if lon < 0 else "E"
    return f"{abs(lat):.1f}° {north} {abs(lon):.1f}° {east}"
