"""Read the fire detections of the selected range."""

from dataclasses import replace
from pathlib import Path

import pandas as pd

import constellation_insights as ci
from constellation_data.fixtures import sample
from constellation_insights.science.page import Selection
from notebooks.shared import publication
from notebooks.shared.window import interval

ROOT = Path(__file__).resolve().parents[3]


def source(root=ROOT):
    """The project with its reader, and where the detections come from."""
    offline = publication.atlas() is None
    project = ci.project(root, read=sample if offline else None)
    return project, "Offline sample" if offline else "Published detections"


def load(project, state):
    page = project.page("fire", state=state)
    if project.read:
        return page
    start, end = interval(state, project.root)
    atlas = publication.selected(start, end)
    data = atlas.study("fire")
    rows = data.to_dataframe().reset_index(drop=True).rename(columns={"value": "frp"})
    rows["time"] = pd.to_datetime(rows.time, utc=True)
    selection = Selection(
        rows, {"frp": data.attrs["unit"]}, data.attrs["description"], start, end
    )
    return replace(page, data=selection)
