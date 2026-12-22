"""The science dashboard frame, independent of a study's data and controls."""

import re
from dataclasses import dataclass
from functools import cache
from html import escape
from pathlib import Path

import marimo as mo

from ..config.session import context
from .assets import url as asset_url
from .layout import _Layout


@cache
def _style():
    return Path(__file__).with_name("study.css").read_text(encoding="utf-8")


@cache
def _controls():
    return Path(__file__).with_name("study-controls.css").read_text(encoding="utf-8")


@dataclass(frozen=True)
class Title:
    title: str
    subtitle: str
    source: str
    eyebrow: str

    def _body(self):
        subtitle = f"<p>{escape(self.subtitle)}</p>" if self.subtitle else ""
        source = (
            '<div class="ci-study-source"><span>Observing source</span>'
            f"<p>{escape(self.source)}</p></div>"
            if self.source
            else ""
        )
        eyebrow = (
            f'<span class="ci-study-eyebrow">{escape(self.eyebrow)}</span>'
            if self.eyebrow
            else ""
        )
        return (
            '<header class="ci-study-heading">'
            '<div class="ci-study-identity">'
            '<svg class="ci-study-emblem" viewBox="0 0 48 48" aria-hidden="true">'
            '<circle cx="24" cy="24" r="14"/>'
            '<ellipse cx="24" cy="24" rx="22" ry="8" transform="rotate(-35 24 24)"/>'
            '<circle class="ci-study-star" cx="34" cy="13" r="3"/></svg>'
            f"<div>{eyebrow}<h1>{escape(self.title)}</h1>{subtitle}</div>"
            f"</div>{source}</header>"
        )

    def _display_(self):
        return mo.Html(f"<style>{_style()}</style>{self._body()}")

    def _repr_html_(self):
        return self._display_().text


def title(text, *, subtitle="", source="", eyebrow=""):
    """A standalone study title that can occupy any workspace area.

    All arguments are plain text. It owns no state or layout, so it can appear
    above a forecast, beside a summary, or inside a custom notebook composition.
    """
    return Title(str(text), str(subtitle), str(source), str(eyebrow))


@dataclass(frozen=True)
class Study:
    title: str
    layout: _Layout
    subtitle: str
    source: str
    accent: str

    def _display_(self):
        heading = title(
            self.title,
            subtitle=self.subtitle,
            source=self.source,
            eyebrow="Phenomenology",
        )
        stars = asset_url("textures/stars.webp", (context() or {}).get("assets"))
        presentation = escape(
            f"--ci-accent:{self.accent};--ci-star-map:url('{stars}')", quote=True
        )
        # Keep the workspace intact: it owns its host token, linked selections,
        # cursor and brush. The frame only provides presentation around it.
        return mo.Html(
            f"<style>{_style()}</style>"
            f'<article class="ci-study" style="{presentation}">'
            f"<ci-theme hidden><style>{_controls()}</style></ci-theme>"
            f"{heading._body()}{self.layout._repr_html_()}</article>"
        )

    def _repr_html_(self):
        return self._display_().text


def study(title, layout, *, subtitle="", source="", accent="#e2c28d"):
    """Frame a workspace or grid in the science dashboard's visual style.

    Native controls and linked outputs keep their identity. The frame adds no
    navigation, data reads or shared state; ordinary workspaces stay unstyled.
    """
    if not isinstance(layout, _Layout):
        raise TypeError("ci.ui.study: pass a ci.ui.workspace() or ci.ui.grid().")
    if not isinstance(accent, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", accent):
        raise ValueError("ci.ui.study: accent must be a six-digit hex color.")
    return Study(str(title), layout, str(subtitle), str(source), accent)
