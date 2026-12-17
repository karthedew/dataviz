"""Named Studio projections for one reactive science notebook."""

from dataclasses import replace

from .plots import Figure


def studio_views(dashboard: Figure) -> tuple[Figure, Figure, Figure]:
    """Give each projection the same pinned inputs, changing only its entry view.

    The surrounding notebook supplies the filters and refresh control. Studio
    renders the selected figure on demand, so this cell never builds extra
    HTML documents or queries a newer snapshot to prepare another view.
    """

    def project(view: str) -> Figure:
        return replace(
            dashboard,
            model={**dashboard.model, "defaultView": view},
            height="calc(100dvh - 2rem)",
        )

    return project("observations"), project("presentation"), project("bulletin")
