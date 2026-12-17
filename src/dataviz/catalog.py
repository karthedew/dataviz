"""Navigation, presentation defaults and notebook discovery."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Study:
    title: str
    icon: str
    color: str
    center: tuple[float, float] = (10, 0)  # latitude, longitude
    body: str = "earth"
    mode: Literal["events", "stations", "series"] = "events"
    symbol: Literal["dot", "bolt", "diamond", "ring"] = "dot"


STUDIES = {
    "weather": Study("Weather", "cloud-sun", "#59c8ff", (32, -95), mode="stations"),
    "lightning": Study("Lightning", "zap", "#b29aff", (0, -65), symbol="bolt"),
    "fire": Study(
        "Fire & Thermal Anomalies", "flame", "#ff985d", (4, 22), symbol="diamond"
    ),
    "earthquake": Study(
        "Earthquakes", "activity", "#61dfb6", (20, -160), symbol="ring"
    ),
    "space_weather": Study(
        "Space weather", "sun", "#ffc361", body="sun", mode="series"
    ),
}

PAGES = {
    **STUDIES,
    "volcanology": Study("Volcanology", "mountain", "#e2c28d", (19.421, -155.287)),
}


def routes() -> dict[str, Path]:
    return {slug: ROOT / f"notebooks/{slug}.py" for slug in ("overview", *PAGES)}
