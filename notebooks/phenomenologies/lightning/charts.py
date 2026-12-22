"""Side-by-side counts for comparing two models on the same bins and scale."""

from html import escape

import marimo as mo


def paired(title, bins, first, second, *, names, unit=""):
    """Two bars per bin. Both series share the bins and the vertical scale."""
    peak = max([*first, *second, 1])
    width, height, top = 640, 150, 24
    step = width / max(len(bins), 1)
    bar = max(step / 2 - 3, 1)
    marks = []
    for i, (label, a, b) in enumerate(zip(bins, first, second, strict=True)):
        x = i * step
        for n, (count, fill) in enumerate(((a, "#b29aff"), (b, "#ffd27a"))):
            h = height * count / peak
            marks.append(
                f'<rect x="{x + 2 + n * (bar + 1):.1f}" y="{top + height - h:.1f}" '
                f'width="{bar:.1f}" height="{h:.1f}" fill="{fill}">'
                f"<title>{escape(names[n])} · {escape(label)} · {count:,}</title></rect>"
            )
        marks.append(
            f'<text x="{x + step / 2:.1f}" y="{top + height + 14}" '
            f'text-anchor="middle">{escape(label)}</text>'
        )
    key = " ".join(
        f'<span style="color:{c}">■</span> {escape(n)}'
        for n, c in zip(names, ("#b29aff", "#ffd27a"), strict=True)
    )
    caption = f"{escape(title)}{f' ({escape(unit)})' if unit else ''}"
    return mo.Html(
        f'<div style="font-size:13px"><strong>{caption}</strong> · {key}'
        f'<svg viewBox="0 0 {width} {top + height + 22}" width="100%" role="img" '
        f'aria-label="{escape(title)}"><g font-size="10" fill="currentColor">'
        f'<text y="12">{peak:,}</text>{"".join(marks)}</g></svg></div>'
    )
