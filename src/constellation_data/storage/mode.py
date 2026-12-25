"""Choose storage before loading any array or notebook dependencies."""

import os
from pathlib import Path


def enabled() -> bool:
    """True for a configured lakehouse, including a MarimoHub workspace."""
    mode = os.getenv("CONSTELLATION_INSIGHTS_STORAGE")
    if mode is None:
        workspace = os.getenv("MARIMOHUB_WORKSPACE_DIR")
        return any(
            key in os.environ
            for key in (
                "POLARIS_URL",
                "CONSTELLATION_INSIGHTS_CATALOG",
                "CONSTELLATION_INSIGHTS_AUTH",
            )
        ) or bool(workspace and (Path(workspace) / "lakehouse.env").is_file())
    if mode not in ("local", "collected", "polaris"):
        raise ValueError(
            "CONSTELLATION_INSIGHTS_STORAGE must be local, collected or polaris"
        )
    return mode == "polaris"


def published() -> bool:
    """True when the app shows publications. Otherwise it shows the bundled sample.

    ``collected`` selects what ``constellation-insights pipeline run`` published on
    this computer.
    """
    return enabled() or os.getenv("CONSTELLATION_INSIGHTS_STORAGE") == "collected"


def viewable(publication) -> bool:
    """False for the bundled sample, which must never pass for current data.

    Weeks collected here before publications carried this mark have none.
    """
    live = publication.get("live")
    return live is True or (live is None and not enabled())
