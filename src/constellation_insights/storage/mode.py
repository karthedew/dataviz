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
    if mode not in ("local", "polaris"):
        raise ValueError("CONSTELLATION_INSIGHTS_STORAGE must be local or polaris")
    return mode == "polaris"
