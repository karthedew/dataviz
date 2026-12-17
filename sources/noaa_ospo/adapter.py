# /// script
# requires-python = ">=3.14"
# dependencies = []
# ///
"""Read what NOAA says about one satellite on its status page."""

import re
from datetime import datetime
from html.parser import HTMLParser

import numpy as np

COLORS = r"(green|yellow|orange|red|blue)\W*"


def decode(path, meta):
    page = _Page()
    page.feed(path.read_text(encoding="utf-8"))
    page.close()
    updated = _find(page.rows, r"Last Updated: (\w+ \d+, \d{4})", "the page")[1]
    return {
        "status": {
            "time": [np.datetime64(datetime.strptime(updated, "%B %d, %Y"), "us")],
            "url": [meta["url"]],
            **_craft(page.rows, meta["set"]["craft"]),
        }
    }


def _craft(rows, name):
    title = "Spacecraft Status Summary"
    section = rows[_find(rows, f"{re.escape(name)} {title}", "the page")[0] + 1 :]
    ends = [i for i, row in enumerate(section) if row[0].endswith(title)]
    section = section[: ends[0]] if ends else section
    cells = [cell for row in section for cell in row]
    notes = [c.partition(":")[2].strip() for c in cells if re.match("Notes?:", c)]
    return {
        "status": [_find(section, "Operational Status: (.+)", name)[1]],
        "notes": [" ".join(notes)],
        "instruments": [_table(section, "Instrument", name)],
        "subsystems": [_table(section, "Subsystem", name)],
    }


def _table(rows, kind, name):
    """Join a table of name, description and color into "ABI green, GLM green"."""
    start = _find(rows, kind, name)[0]
    if rows[start] != [kind, "Description", "Status"]:
        raise ValueError(f"the {kind} table of {name} has the columns {rows[start]}")
    parts = []
    for row in rows[start + 1 :]:
        if len(row) != 3:
            break
        # The page leaves the color out when no status was reported.
        if row[2] and not re.fullmatch(COLORS, row[2], re.IGNORECASE):
            raise ValueError(f"{name} {row[0]} has the unknown status {row[2]!r}")
        parts.append(f"{row[0]} {row[2].lower() or 'not reported'}")
    if not parts:
        raise ValueError(f"the {kind} table of {name} is empty")
    return ", ".join(parts)


def _find(rows, pattern, within):
    """The position of the first row with such a cell, and the text it captured."""
    for i, row in enumerate(rows):
        for cell in row:
            if match := re.fullmatch(pattern, cell):
                return i, match[match.lastindex or 0]
    raise ValueError(f"{within} has no {pattern!r}. The page layout has changed")


class _Page(HTMLParser):
    """Collects table rows as lists of cells, and any other text as a list of one."""

    def __init__(self):
        super().__init__()
        self.rows, self._cells, self._text = [], [], []

    def handle_starttag(self, tag, attrs):
        if tag in ("td", "th"):
            self._text = []
        elif tag in ("tr", "table", "p", "h1", "h2", "h3", "h4"):
            self._end()

    def handle_endtag(self, tag):
        if tag in ("td", "th"):
            self._cells.append(self._take())
        elif tag in ("tr", "table", "p", "h1", "h2", "h3", "h4"):
            self._end()

    def handle_data(self, data):
        self._text.append(data)

    def close(self):
        super().close()
        self._end()

    def _take(self):
        text, self._text = " ".join("".join(self._text).split()), []
        return text

    def _end(self):
        text = self._take()
        if self._cells or text:
            self.rows.append(self._cells or [text])
        self._cells = []
