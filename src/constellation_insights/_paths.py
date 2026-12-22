"""Installed assets and project discovery, independent of module nesting."""

import os
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
ASSETS = PACKAGE / "assets"


def project_root() -> Path:
    """Find project data beside its declaration, never inside an installed wheel."""
    configured = os.getenv("CONSTELLATION_INSIGHTS_CONFIG") or os.getenv(
        "CONSTELLATION_INSIGHTS_DEV_CONFIG"
    )
    if configured:
        return Path(configured).expanduser().resolve(strict=True).parent
    cwd = Path.cwd().resolve()
    for parent in (cwd, *cwd.parents):
        if (parent / "constellation-insights.toml").is_file():
            return parent
    checkout = PACKAGE.parents[1]
    if (checkout / "constellation-insights.toml").is_file():
        return checkout
    return cwd
