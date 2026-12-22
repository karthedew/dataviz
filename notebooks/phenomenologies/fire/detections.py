"""Bind the Fire notebook's radiative power field to the selected observations."""

from dataclasses import replace

import pandas as pd

from constellation_insights.science.fixtures import Selection
from notebooks.shared import publication
from notebooks.shared.window import interval


def load(project, state):
    page = project.page("fire", state=state)
    if project.fixtures:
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
