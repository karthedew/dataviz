"""Choices that linked components, Python cells and the shared URL agree on.

A selection or interval only describes a choice. Its ``ui`` is the Marimo control
that carries committed changes to Python. Bind that control in its own cell.
"""

import hashlib
import itertools
import json
import re
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from html import escape

import marimo as mo

# The browser keeps the newest declaration of a name. Starting at the clock keeps
# the order when a restarted process serves a page that is still open.
_SEQUENCE = itertools.count(time.time_ns() // 1000)

# The host ignores longer values, because they end up in the page address.
LONGEST = 200


def _check_name(kind, name):
    if not isinstance(name, str) or not re.fullmatch("[a-z][a-z0-9_]*", name):
        raise ValueError(
            f"{kind} name {name!r}: use lowercase letters, digits and underscores."
        )


def link_value(name):
    """The value and data version that the page address carries for a shared name."""
    if not mo.running_in_notebook():
        return None, None
    params = mo.query_params().to_dict()

    def text(key):
        value = params.get(key)
        return str(value) if isinstance(value, (str, int, float)) else None

    return text(f"sel.{name}"), text(f"sel.{name}.v")


def carried():
    """Whether the shell reloaded this notebook for a new time range.

    The address then still holds the choices made in the old range. Unlike a link
    that someone made, a choice the new range lacks is simply gone.
    """
    return mo.running_in_notebook() and mo.query_params().get("_ci_carried") == "1"


def table_rows(data):
    """Records and column names of a frame, a mapping of columns or a list of records."""
    if hasattr(data, "to_dict"):
        return data.to_dict("records"), list(data.columns)
    if isinstance(data, Mapping):
        values = zip(*data.values(), strict=True)
        return [dict(zip(data, row, strict=True)) for row in values], list(data)
    rows = list(data)
    # An empty list says nothing about its columns.
    return rows, list(rows[0]) if rows else None


def mark(key):
    """The attribute that ties an element of your own HTML or SVG to a record."""
    key = key.item() if hasattr(key, "item") else key
    return f'data-ci-id="{escape(str(key), quote=True)}"'


def _revision(text):
    """The revision of a message from the browser, or None for any other text."""
    try:
        message = json.loads(text)
    except TypeError, ValueError:
        return None
    if not isinstance(message, dict) or message.get("v") != 1:
        return None
    revision = message.get("revision")
    return revision if type(revision) is int else None


class _Committed(mo.ui.text):
    """A hidden text control. Marimo reruns the cells that use it when it changes."""

    def __init__(self, declaration, initial):
        self._declaration = declaration
        self._newest = 0
        super().__init__(value=json.dumps(initial), debounce=False)

    def _update(self, value):
        # Marimo can apply two quick changes in the wrong order. Each change in the
        # browser has a higher revision, so an older one that arrives late is ignored.
        revision = _revision(value)
        if revision is not None:
            if revision < self._newest:
                return
            self._newest = revision
        super()._update(value)

    def _message(self):
        try:
            message = json.loads(super().value)
        except ValueError:
            return {}
        if not isinstance(message, dict) or message.get("v") != 1:
            return {}
        return message if message.get("name") == self._declaration.name else {}

    @property
    def revision(self):
        """How many times the choice has changed in this tab."""
        revision = self._message().get("revision")
        return revision if type(revision) is int else 0


class SelectedID(_Committed):
    """The committed ID. Read ``value`` and ``status`` in another cell."""

    def _read(self):
        message, chosen = self._message(), self._declaration
        if message.get("scope") != chosen.scope or message.get("id") is None:
            return None, "empty"
        # Only the first value can come from a link made with other data.
        if chosen.outdated and not self.revision:
            return None, "unavailable"
        if (key := message["id"]) not in chosen.ids:
            return None, "unavailable"
        return chosen.ids[key], "selected"

    @property
    def value(self):
        return self._read()[0]

    @property
    def status(self):
        """``empty``, ``selected``, or ``unavailable`` for a link to missing data."""
        return self._read()[1]


class SelectedRange(_Committed):
    """The filter a scientist applied. ``value`` is None or a (start, end) UTC pair."""

    @property
    def value(self):
        message = self._message()
        try:
            start, end = (
                datetime.fromisoformat(message[k]).astimezone(UTC)
                for k in ("from", "to")
            )
        except KeyError, TypeError, ValueError:
            return None
        return (start, end) if start < end else None


class Field:
    """One column of a selection's source, such as a flare's peak time."""

    def __init__(self, selection, name):
        self.selection, self.name = selection, name


class Selection:
    """One linked record, identified by a stable key and the version of its data."""

    def __init__(self, name, *, source, key, version=None, requested=None):
        _check_name("Selection", name)
        self.name, self.key = name, key
        self.rows, self.columns = table_rows(source)
        self.ids = {}
        if self.columns is not None and key not in self.columns:
            raise ValueError(f"Selection {name!r}: the source has no {key!r} column.")
        for n, row in enumerate(self.rows):
            value = row.get(key)
            value = value.item() if hasattr(value, "item") else value
            if type(value) not in (str, int) or value == "":
                raise ValueError(
                    f"Selection {name!r}: row {n} has {key}={value!r}. "
                    "Use text or whole-number IDs."
                )
            if len(str(value)) > LONGEST:
                raise ValueError(
                    f"Selection {name!r}: row {n} has {len(str(value))} characters in "
                    f"{key}. Use at most {LONGEST}, because the page address carries it."
                )
            if str(value) in self.ids:
                raise ValueError(
                    f"Selection {name!r}: {key}={value!r} appears more than once."
                )
            self.ids[str(value)] = value
        self.version = "" if version is None else str(version)
        if len(self.version) > LONGEST:
            raise ValueError(
                f"Selection {name!r}: version has {len(self.version)} characters. "
                f"Use at most {LONGEST}, such as a hash of the data."
            )
        identity = json.dumps([name, self.version, list(self.ids)])
        self.scope = hashlib.blake2s(identity.encode(), digest_size=6).hexdigest()
        self.outdated = self.dropped = False
        if requested is None:
            requested, linked = link_value(name)
            # An ID can mean another event in other data, so never guess.
            self.outdated = linked is not None and linked != self.version
            lacking = self.outdated or requested not in self.ids
            if requested is not None and lacking and carried():
                # The browser then takes it out of the address.
                requested, self.outdated, self.dropped = None, False, True
        self.requested = None if requested is None else str(requested)
        self.seq = next(_SEQUENCE)
        self.ui = SelectedID(
            self,
            {
                "v": 1,
                "name": name,
                "scope": self.scope,
                "revision": 0,
                "id": self.requested,
            },
        )

    @property
    def value(self):
        raise AttributeError(
            "Read the committed ID in another cell: "
            f"chosen = {self.name}.ui, then chosen.value."
        )

    def field(self, name):
        """A column of the source, for example ``marker=flare.field("peak")``."""
        if self.columns is not None and name not in self.columns:
            raise ValueError(f"Selection {self.name!r} has no field {name!r}.")
        return Field(self, name)

    def mark(self, key):
        """An attribute for one record's element in your own chart.

        ``f'<circle {storm.mark(row.id)} cx="{x}" cy="{y}" r="5"/>'``. Then pass the
        chart to ``ci.ui.link``.
        """
        key = key.item() if hasattr(key, "item") else key
        if str(key) not in self.ids:
            raise ValueError(f"Selection {self.name!r} has no record {key!r}.")
        return mark(key)

    def spec(self):
        """What the browser needs to validate a choice."""
        known = not self.outdated and self.requested in self.ids
        status = "selected" if known else "unavailable"
        return {
            "name": self.name,
            "version": self.version,
            "scope": self.scope,
            "seq": self.seq,
            "ids": list(self.ids),
            "requested": self.requested,
            "status": "empty" if self.requested is None else status,
            "dropped": self.dropped,
        }


class Interval:
    """A UTC range brushed on one chart and applied to the outputs that name it."""

    def __init__(self, name):
        _check_name("Interval", name)
        self.name = name
        self.seq = next(_SEQUENCE)
        self.ui = SelectedRange(
            self, {"v": 1, "name": name, "revision": 0, "from": None, "to": None}
        )

    @property
    def value(self):
        raise AttributeError(
            "Read the applied range in another cell: "
            f"applied = {self.name}.ui, then applied.value."
        )

    def spec(self):
        return {"name": self.name, "seq": self.seq}


def selection(name, *, source, key, version=None, requested=None):
    """Declare a linked choice of one record.

    Components that take ``selection=`` highlight and change it together. Each name
    belongs to one selection in a notebook. The page address carries the choice as
    ``sel.<name>`` and its data version as ``sel.<name>.v``.
    """
    return Selection(name, source=source, key=key, version=version, requested=requested)


def interval(name):
    """Declare a time filter. Pass it to ``brush=`` and to each ``filter=``."""
    return Interval(name)
