"""The science dashboard frame, independent of a study's data and controls."""

import json
import re
from dataclasses import dataclass
from functools import cache
from html import escape
from pathlib import Path

import marimo as mo

from ..notebook_state.session import context
from .assets import read
from .assets import url as asset_url
from .content import markup
from .layout import _Layout


@cache
def _style():
    return Path(__file__).with_name("study.css").read_text(encoding="utf-8")


@cache
def _controls():
    return Path(__file__).with_name("study-controls.css").read_text(encoding="utf-8")


@cache
def _icons():
    return json.loads(read("vendor/icons.json"))


def _emblem(icon):
    if icon and (paths := _icons().get(icon)):
        return (
            '<svg class="ci-study-icon" viewBox="0 0 24 24" aria-hidden="true">'
            f"{paths}</svg>"
        )
    return (
        '<svg class="ci-study-emblem" viewBox="0 0 48 48" aria-hidden="true">'
        '<circle cx="24" cy="24" r="14"/>'
        '<ellipse cx="24" cy="24" rx="22" ry="8" transform="rotate(-35 24 24)"/>'
        '<circle class="ci-study-star" cx="34" cy="13" r="3"/></svg>'
    )


def _line(value):
    """A paragraph of text, or a block for Marimo output, which <p> cannot hold."""
    if isinstance(value, str):
        return f"<p>{escape(value)}</p>"
    return f'<div class="ci-study-text">{markup(value)}</div>'


def _content(value):
    """Marimo outputs stay live. Everything else is text."""
    return value if isinstance(value, mo.Html) else str(value)


def _present(value):
    return not isinstance(value, str) or bool(value)


@dataclass(frozen=True)
class Title:
    title: object
    subtitle: object
    source: object
    eyebrow: object
    controls: tuple = ()

    def _body(self, icon=None):
        subtitle = _line(self.subtitle) if _present(self.subtitle) else ""
        source = (
            '<div class="ci-study-source"><span>Observing source</span>'
            f"{_line(self.source)}</div>"
            if _present(self.source)
            else ""
        )
        eyebrow = (
            f'<span class="ci-study-eyebrow">{markup(self.eyebrow)}</span>'
            if _present(self.eyebrow)
            else ""
        )
        controls = "".join(f"<div>{markup(item)}</div>" for item in self.controls)
        controls = f'<div class="ci-actions">{controls}</div>' if controls else ""
        return (
            '<header class="ci-study-heading">'
            '<div class="ci-study-identity">'
            f"{_emblem(icon)}"
            f"<div>{eyebrow}<h1>{markup(self.title)}</h1>{subtitle}</div>"
            f"</div>{controls}{source}</header>"
        )

    def _display_(self):
        return mo.Html(f"<style>{_style()}</style>{self._body()}")

    def _repr_html_(self):
        return self._display_().text


def _checked(caller, controls):
    if isinstance(controls, (str, mo.Html)) or not hasattr(controls, "__iter__"):
        raise TypeError(f"{caller}: pass controls as a list.")
    return tuple(controls)


def title(text, *, subtitle="", source="", eyebrow="", controls=()):
    """A standalone study title that can occupy any workspace area.

    Each argument is plain text or a Marimo output, and ``controls`` lists Marimo
    controls to show beside the heading. It owns no state or layout, so it can appear
    above a forecast, beside a summary, or inside a custom notebook composition.
    """
    return Title(
        *(_content(part) for part in (text, subtitle, source, eyebrow)),
        _checked("ci.ui.title", controls),
    )


@dataclass(frozen=True)
class Study:
    title: object
    layout: _Layout
    subtitle: object
    source: object
    accent: str
    icon: str | None = None
    wide_sidebar: bool = False
    controls: tuple = ()

    def _display_(self):
        heading = title(
            self.title,
            subtitle=self.subtitle,
            source=self.source,
            controls=self.controls,
        )
        stars = asset_url("textures/stars.webp", (context() or {}).get("assets"))
        presentation = escape(
            f"--ci-accent:{self.accent};--ci-star-map:url('{stars}')", quote=True
        )
        sidebar = " data-wide-sidebar" if self.wide_sidebar else ""
        # Keep the workspace intact: it owns its host token, linked selections,
        # cursor and brush. The frame only provides presentation around it.
        return mo.Html(
            f"<style>{_style()}</style>"
            f'<article class="ci-study"{sidebar} style="{presentation}">'
            f"<ci-theme hidden><style>{_controls()}</style></ci-theme>"
            f"{heading._body(self.icon)}{self.layout._repr_html_()}</article>"
        )

    def _repr_html_(self):
        return self._display_().text


def study(
    title,
    layout,
    *,
    subtitle="",
    source="",
    accent="#e2c28d",
    icon=None,
    wide_sidebar=False,
    controls=(),
):
    """Frame a workspace or grid in the science dashboard's visual style.

    Native controls and linked outputs keep their identity. The frame adds no
    navigation, data reads or shared state; ordinary workspaces stay unstyled.
    Set icon to a bundled icon name or omit it for the orbit emblem.
    The title, subtitle and source take text or Marimo outputs. List Marimo controls
    in ``controls`` to show them in the heading.
    Set wide_sidebar=True for a wider right panel beside the main scene.
    """
    if not isinstance(layout, _Layout):
        raise TypeError("ci.ui.study: pass a ci.ui.workspace() or ci.ui.grid().")
    if not isinstance(accent, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", accent):
        raise ValueError("ci.ui.study: accent must be a six-digit hex color.")
    if icon is not None and (not isinstance(icon, str) or icon not in _icons()):
        raise ValueError("ci.ui.study: icon must be a bundled icon name.")
    if not isinstance(wide_sidebar, bool):
        raise TypeError("ci.ui.study: wide_sidebar must be True or False.")
    return Study(
        _content(title), layout, _content(subtitle), _content(source), accent, icon,
        wide_sidebar, _checked("ci.ui.study", controls),
    )  # fmt: skip
