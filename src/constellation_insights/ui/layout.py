"""Arrange any Marimo outputs in a workspace. Layouts never rerun a data query."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from html import escape
from math import isfinite
from pathlib import Path

import marimo as mo

from ..notebook_state.selections import LONGEST, _check_name, carried, link_value
from .linked import component, runtime


@cache
def _style():
    css = Path(__file__).with_name("workspace.css").read_text(encoding="utf-8")
    return f"<style>{css}</style>"


def _html(output):
    """Nested layouts join the outer one, so they bring no style, script or store."""
    if isinstance(output, _Layout):
        return output._body()
    return mo.as_html(output).text


def _shared_values(caller, values):
    """Each name with its text and data version. None clears both."""
    pairs = {}
    for name, value in (values or {}).items():
        _check_name(caller, name)
        text, version = value if isinstance(value, tuple) else (value, None)
        for key, entry in ((name, text), (f"{name} version", version)):
            if entry is None:
                continue
            if not isinstance(entry, str):
                raise TypeError(
                    f"{caller}: {key} is a {type(entry).__name__}. Use text or None."
                )
            if not 1 <= len(entry) <= LONGEST:
                raise ValueError(
                    f"{caller}: {key} needs 1 to {LONGEST} characters, "
                    f"not {len(entry)}."
                )
        pairs[name] = [text, None if text is None else version]
    return pairs


@dataclass(frozen=True)
class Row:
    outputs: tuple
    height: int
    columns: tuple | list | None = None


@dataclass(frozen=True)
class Region:
    output: object
    framed: bool
    min_height: int | None
    compact_min_height: int | None = None

    def __post_init__(self):
        if self.output is None:
            raise ValueError("ci.ui.region needs an output; None cannot fill a region.")
        if isinstance(self.output, Region):
            raise TypeError(
                "ci.ui.region already wraps this output. Set its options once."
            )
        if type(self.framed) is not bool:
            raise TypeError("ci.ui.region framed must be True or False.")
        for name in ("min_height", "compact_min_height"):
            value = getattr(self, name)
            if value is not None and (type(value) is not int or value <= 0):
                raise ValueError(
                    f"ci.ui.region {name} needs a positive whole number of CSS pixels."
                )
        if self.compact_min_height is not None and self.min_height is None:
            raise ValueError(
                "ci.ui.region compact_min_height requires min_height for wider screens."
            )


def region(output, *, framed=True, min_height=None, compact_min_height=None):
    """Choose a workspace area's or grid cell's frame and minimum height.

    The output keeps its widget identity and linked selections. ``framed=False``
    removes the surrounding card so the workspace background remains visible.
    ``min_height`` reserves CSS pixels; taller content can still grow the region.
    ``compact_min_height`` explicitly replaces that minimum when the workspace is
    at most 760px wide. Without it, the original minimum applies at every width.
    """
    return Region(output, framed, min_height, compact_min_height)


def _region_html(output, classes, *, tag="section", area=None):
    style = [f"--ci-area:{area}"] if area else []
    if isinstance(output, Region):
        if not output.framed:
            classes += " ci-unframed"
        if output.min_height is not None:
            classes += " ci-sized"
            style.append(f"--ci-region-min-height:{output.min_height}px")
        if output.compact_min_height is not None:
            style.append(
                f"--ci-region-compact-min-height:{output.compact_min_height}px"
            )
        output = output.output
    attrs = f' data-area="{area}"' if area else ""
    if style:
        attrs += f' style="{";".join(style)}"'
    return f'<{tag} class="{classes}"{attrs}>{_html(output)}</{tag}>'


def row(*outputs, height=240, columns=None):
    """One to three outputs, with optional positive relative column widths.

    Columns are equal by default. ``columns=(3, 1)`` gives the first output three
    times the width of the second. Rows grow when content needs more room, and
    outputs stack below the workspace's 760px breakpoint.
    """
    return Row(outputs, height, columns)


def _columns(columns, width, caller):
    """Validate and serialize the same relative widths for rows and named areas."""
    if columns is None:
        columns = (1,) * width
    if not isinstance(columns, (tuple, list)) or len(columns) != width:
        raise ValueError(f"{caller} columns needs {width} positive relative widths.")
    if any(
        type(value) not in (int, float) or not isfinite(value) or value <= 0
        for value in columns
    ):
        raise ValueError(f"{caller} column widths must be finite positive numbers.")
    return " ".join(f"minmax(0, {value:g}fr)" for value in columns)


def _check_rows(rows):
    if not rows:
        raise ValueError("ci.ui.grid() needs at least one ci.ui.row().")
    for n, entry in enumerate(rows, 1):
        if not isinstance(entry, Row):
            raise TypeError(
                f"Grid row {n} is a {type(entry).__name__}. "
                "Wrap its outputs in ci.ui.row()."
            )
        count = len(entry.outputs)
        if not 1 <= count <= 3:
            kinds = ", ".join(type(output).__name__ for output in entry.outputs)
            found = f"{count} outputs ({kinds})" if count else "no outputs"
            raise ValueError(
                f"Grid row {n} has {found}. "
                "Use one to three outputs in each ci.ui.row()."
            )
        for k, output in enumerate(entry.outputs, 1):
            if output is None:
                raise ValueError(
                    f"Grid row {n}, output {k} is None. "
                    "Return the output from its cell or remove it."
                )
        if type(entry.height) is not int or entry.height <= 0:
            raise ValueError(
                f"Grid row {n} has height={entry.height!r}. "
                "Use a positive whole number of CSS pixels."
            )
        _columns(entry.columns, count, f"Grid row {n}")


class _Layout:
    def _display_(self):
        # Only the outermost layout is displayed, so assets and the token appear once.
        # The host accepts messages only with the token it put in the frame address.
        token = mo.query_params().get("_ci_host") if mo.running_in_notebook() else None
        host = f' data-host="{escape(token)}"' if isinstance(token, str) else ""
        return mo.Html(
            f'{_style()}<div class="ci-workspace"{host}>{self._body()}</div>{runtime()}'
        )

    def _repr_html_(self):
        return self._display_().text


class Grid(_Layout):
    def __init__(self, rows):
        _check_rows(rows)
        self.rows = rows

    def _body(self):
        rows = []
        for n, entry in enumerate(self.rows, 1):
            columns = _columns(entry.columns, len(entry.outputs), f"Grid row {n}")
            cells = "".join(
                _region_html(output, "ci-cell", tag="div") for output in entry.outputs
            )
            rows.append(
                f'<div class="ci-row ci-cols-{len(entry.outputs)}" '
                f'style="--ci-row-height:{entry.height}px;'
                f'--ci-row-columns:{columns}">'
                f"{cells}</div>"
            )
        return f'<div class="ci-grid">{"".join(rows)}</div>'


class _Areas:
    """Named grid areas, rendered once in the template's reading order."""

    def __init__(self, areas, template, columns):
        if not isinstance(areas, Mapping) or not areas:
            raise ValueError(
                "ci.ui.workspace areas needs a nonempty mapping of names to outputs."
            )
        for name, output in areas.items():
            if (
                not isinstance(name, str)
                or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", name)
                or name.lower()
                in {
                    "none",
                    "auto",
                    "span",
                    "inherit",
                    "initial",
                    "unset",
                    "revert",
                    "revert-layer",
                    "default",
                }
            ):
                raise ValueError(
                    f"Workspace area {name!r} is not a valid name. "
                    "Use a letter followed by letters, digits, hyphens or underscores; "
                    "CSS keywords are reserved."
                )
            if output is None:
                raise ValueError(
                    f"Workspace area {name!r} is None. Return its output or remove the area."
                )
        if template is None:
            template = tuple(areas)
        if (
            isinstance(template, str)
            or not isinstance(template, (tuple, list))
            or not template
        ):
            raise ValueError(
                "Workspace template needs a list of rows, such as "
                "['forecast forecast', 'main right']."
            )
        rows = []
        for n, line in enumerate(template, 1):
            if not isinstance(line, str) or not line.split():
                raise ValueError(
                    f"Workspace template row {n} needs space-separated area names."
                )
            rows.append(line.split())
        width = len(rows[0])
        if any(len(line) != width for line in rows):
            raise ValueError(
                "Workspace template rows must have the same number of columns."
            )
        names = list(
            dict.fromkeys(name for line in rows for name in line if name != ".")
        )
        missing = [name for name in names if name not in areas]
        unused = [name for name in areas if name not in names]
        if missing:
            raise ValueError(
                f"Workspace template uses unknown areas: {', '.join(missing)}."
            )
        if unused:
            raise ValueError(
                f"Workspace areas missing from the template: {', '.join(unused)}."
            )
        for name in names:
            cells = [
                (r, c)
                for r, line in enumerate(rows)
                for c, cell in enumerate(line)
                if cell == name
            ]
            row_ids, col_ids = zip(*cells, strict=True)
            rectangle = (max(row_ids) - min(row_ids) + 1) * (
                max(col_ids) - min(col_ids) + 1
            )
            if len(cells) != rectangle:
                raise ValueError(
                    f"Workspace area {name!r} must form one rectangle in the template."
                )
        self.outputs = {name: areas[name] for name in names}
        self.template = " ".join(f'"{" ".join(line)}"' for line in rows)
        self.columns = _columns(columns, width, "Workspace")

    def _body(self):
        cells = []
        for name, output in self.outputs.items():
            compatibility = f" ci-{name}" if name in {"left", "main", "right"} else ""
            cells.append(
                _region_html(output, f"ci-region ci-area{compatibility}", area=name)
            )
        style = escape(
            f"--ci-area-template:{self.template};--ci-area-columns:{self.columns}",
            quote=True,
        )
        return f'<div class="ci-areas" style="{style}">{"".join(cells)}</div>'


class Workspace(_Layout):
    def __init__(
        self, left, main, right, grid, share, areas=None, template=None, columns=None
    ):
        self.areas = None
        if areas is not None:
            if any(value is not None for value in (left, main, right, grid)):
                raise ValueError(
                    "Use workspace areas and template, or left/main/right/grid, not both. "
                    "A named area can contain a ci.ui.grid()."
                )
            self.areas = _Areas(areas, template, columns)
        elif template is not None or columns is not None:
            raise ValueError(
                "Workspace template and columns require areas={name: output}."
            )
        if grid is not None and not isinstance(grid, Grid):
            raise TypeError("Pass grid=ci.ui.grid(ci.ui.row(...)).")
        regions = {"left": left, "main": main, "right": right}
        self.regions = {k: v for k, v in regions.items() if v is not None}
        self.grid = grid
        if not self.regions and grid is None and self.areas is None:
            raise ValueError(
                "ci.ui.workspace() needs at least one of left, main, right or grid."
            )
        self.share = _shared_values("ci.ui.workspace share", share)

    def _body(self):
        parts = []
        if self.share:
            view = {"values": self.share, "outdated": _outdated(self.share)}
            if carried():
                # A new time range changed the versions. The browser renews them.
                view["carried"] = True
            parts.append(component("ci-share", view).text)
        if self.areas is not None:
            parts.append(self.areas._body())
        if self.regions:
            cells = "".join(
                _region_html(output, f"ci-region ci-{name}")
                for name, output in self.regions.items()
            )
            names = " ".join(self.regions)
            parts.append(f'<div class="ci-top" data-regions="{names}">{cells}</div>')
        if self.grid is not None:
            parts.append(self.grid._body())
        return "".join(parts)


def _outdated(values):
    """Names whose link was made with another version of the same choice."""
    names = []
    for name, (text, version) in values.items():
        linked, made_with = link_value(name)
        if linked is not None and linked == text and made_with not in (None, version):
            names.append(name)
    return names


def grid(*rows):
    """Stack rows from ``ci.ui.row``. Each row sets its own number of columns."""
    return Grid(rows)


def workspace(
    *,
    left=None,
    main=None,
    right=None,
    grid=None,
    share=None,
    areas=None,
    template=None,
    columns=None,
):
    """Arrange outputs in named areas, or optional regions above a grid.

    ``areas`` maps names to any Marimo outputs. Each string in ``template`` is a row
    of space-separated names; repeating a name spans a rectangular area, and ``.``
    leaves a gap. ``columns`` sets positive relative widths, such as ``(3, 1)``.
    Without a template, areas stack in mapping order. On narrow screens they stack
    in the template's reading order. Do not mix areas with left/main/right/grid.

    ``share`` maps names to the text that the page address should carry, or to
    ``(text, version)`` when the choice depends on the data. Use None to clear one.
    """
    return Workspace(left, main, right, grid, share, areas, template, columns)


def shared(name, default, options=None):
    """The starting value of a choice that the page address can carry.

    Values outside ``options`` give the default. Pass the current value, and a version
    when it depends on the data, to ``ci.ui.workspace(share=...)``. The workspace then
    updates the address and says when a link was made with another version.
    """
    _check_name("ci.ui.shared", name)
    linked, _ = link_value(name)
    return linked if linked and (options is None or linked in options) else default


def open_view(view, *, label, values=None):
    """A button that opens another view of this study with the given shared values.

    Use None to clear a value. The button appears only inside the application.
    """
    if not isinstance(view, str) or not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_-]*", view):
        raise ValueError(f"ci.ui.open_view: {view!r} is not the name of a view folder.")
    values = _shared_values("ci.ui.open_view", values)
    return component("ci-open", {"view": view, "label": label, "values": values})
