"""What the application tells each notebook session about the page it serves.

The host adds this to every request of a session. Nothing in an address can change it.
"""

import os
from dataclasses import dataclass
from types import MappingProxyType

KEY = "constellation_insights"


@dataclass(frozen=True)
class Instrument:
    code: str
    slug: str
    name: str
    description: str
    url: str


@dataclass(frozen=True)
class Satellite:
    """A satellite as its constellation package declares it."""

    id: str
    name: str
    constellation: str
    agency: str
    color: str
    summary: str
    url: str
    instruments: tuple[Instrument, ...]


def describe(platform) -> dict:
    """Plain values of a catalog member, without file paths or collection settings."""
    return {
        "id": platform.id,
        "name": platform.name,
        "constellation": platform.group_name,
        "agency": platform.agency,
        "color": platform.color or "",
        "summary": platform.summary,
        "url": platform.url,
        "instruments": [
            {
                "code": sensor.code,
                "slug": sensor.slug,
                "name": sensor.name,
                "description": sensor.description,
                "url": sensor.url,
            }
            for sensor in platform.instruments
        ],
    }


def context() -> dict | None:
    """The host's description of this session, or None outside the application."""
    import marimo as mo

    request = mo.app_meta().request
    return request.meta.get(KEY) if request else None


def satellite_values() -> dict | None:
    """The satellite of this session: the host's, else the one ci dev selected."""
    host = context()
    if host is not None:
        return host["satellite"]
    config = os.getenv("CONSTELLATION_INSIGHTS_DEV_CONFIG")
    chosen = os.getenv("CONSTELLATION_INSIGHTS_DEV_SATELLITE")
    if not (config and chosen):
        return None
    from ..config.application import load_app

    return describe(load_app(config).satellites[chosen])


def satellite() -> Satellite:
    values = satellite_values()
    if values is None:
        raise LookupError(
            "This notebook has no satellite. Open it at /soh/<NORAD ID>/, or bind it "
            "with soh_notebook and run ci dev <notebook>."
        )
    sensors = tuple(Instrument(**sensor) for sensor in values["instruments"])
    return Satellite(**{**values, "instruments": sensors})


def state(controls=None):
    """Read local controls, editor defaults or the hosted tab's shared choices.

    On a State of Health page ``satellite`` holds the NORAD ID.
    """
    import marimo as mo

    if controls is not None:
        from ..ui import control_values

        values = dict(control_values(controls))
    elif config := os.getenv("CONSTELLATION_INSIGHTS_DEV_CONFIG"):
        from ..config.application import load_app

        values = dict(load_app(config).state({}).values)
    else:
        params = mo.query_params().to_dict() if mo.running_in_notebook() else {}
        values = {
            k.removeprefix("ci_"): str(v)
            for k, v in params.items()
            if k.startswith("ci_") and isinstance(v, (str, int, float))
        }
        if (context() or {}).get("satellites"):
            # The host names the satellite. One in the address is not from us.
            values.pop("satellite", None)
    if current := satellite_values():
        values["satellite"] = current["id"]
    return MappingProxyType(values)
