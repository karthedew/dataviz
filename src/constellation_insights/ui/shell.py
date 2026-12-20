"""Shared page appearance for arbitrary Marimo outputs."""

import re
from html import escape
from pathlib import Path

import marimo as mo

STYLE = Path(__file__).with_name("shell.css").read_text(encoding="utf-8")


def dashboard(
    title, *panels, summary="", metrics=None, status="", note="", accent="#e2c28d"
):
    """Compose ordinary Python values and native Marimo outputs in one page."""
    if not re.fullmatch("#[a-fA-F0-9]{6}", accent):
        raise ValueError("Use a six-digit hex accent color")
    content = [
        f'<style>{STYLE}</style><article class="ci-page" style="--ci-accent:{accent}">'
    ]
    if status:
        content.append(f"<small>{escape(status)}</small>")
    content.append(f"<h1>{escape(title)}</h1>")
    if summary:
        content.append(f"<p>{escape(summary)}</p>")
    if metrics:
        content.append("<dl>")
        for label, value in metrics.items():
            content.append(
                f"<div><dt>{escape(label)}</dt><dd>{escape(str(value))}</dd></div>"
            )
        content.append("</dl>")
    for panel in panels:
        content.append(f"<section>{mo.as_html(panel).text}</section>")
    if note:
        content.append(f"<footer>{escape(note)}</footer>")
    return mo.Html("".join(content) + "</article>")
