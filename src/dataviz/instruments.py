"""Instrument metadata shared by declarations and archived mission profiles."""

import re
from urllib.parse import urlsplit


def legacy_slug(code: str) -> str:
    """Give a pre-slug instrument a stable address without changing its code."""
    slug = re.sub(r"[^a-z0-9]+", "-", code.lower()).strip("-") or "instrument"
    return slug if slug[0].isalpha() else f"instrument-{slug}"


def instrument_slug(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(
        r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", value
    ):
        raise ValueError(
            "instrument slug must use lowercase letters, digits and single hyphens"
        )
    return value


def https_url(value: str) -> str:
    if not isinstance(value, str):
        raise TypeError("URL must be HTTPS without credentials")
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or "\\" in value
        or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value)
    ):
        raise ValueError("URL must be HTTPS without credentials")
    return value


def instrument_profile(sensor: dict) -> dict:
    """Fill metadata absent in older snapshots while preserving their content."""
    return {
        "name": "",
        "description": "",
        "url": "",
        "slug": legacy_slug(sensor["code"]),
        **sensor,
    }
