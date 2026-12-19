"""Place every dataset, product, page and notebook under the platforms it uses.

Links are computed. A file declares what it reads, each dataset records which
platforms its rows came from, and joining the two gives the tree. `[context]`
reads, such as orbits used for geometry, never place anything.

Everything declared is a node. One whose data has no rows yet has no parent.
"""

from dataclasses import dataclass
from datetime import UTC, datetime

from .declare import Declarations

_PREFIX = {
    "constellation": "c",
    "satellite": "s",
    "platform": "s",
    "dataset": "d",
    "product": "d",
    "phenomenon": "p",
    "notebook": "n",
}
# Some delay between an observation and its publication is normal.
_LATE = 2


@dataclass(frozen=True)
class _Seen:
    """Rows of one dataset from one platform."""

    dataset: str
    platform: str
    age: int
    late: bool
    health: str | None


def build(decls: Declarations, lake, *, now: datetime | None = None) -> dict:
    """Return the Tree JSON. `lake` is only asked for `info`, never for rows."""
    coverage = _Coverage(decls, lake, now or datetime.now(UTC))
    nodes, placed = {}, {id: [] for id in decls.platforms}

    def add(kind, id, title, seen, *, children=(), why=None):
        key = _key(kind, id)
        nodes[key] = _node(key, kind, id, title, seen, children, why)
        return key

    def place(key, seen):
        for platform in dict.fromkeys(s.platform for s in seen):
            placed[platform].append(key)

    for id, dataset in decls.datasets.items():
        seen = coverage.of(id)
        place(add("dataset", id, dataset.title, seen), seen)
    for product in decls.products.values():
        id = f"derived/{product.id}"
        inputs = coverage.read(product.inputs.values())
        place(add("product", id, product.name, coverage.of(id), why=inputs), inputs)
    for page in sorted(decls.phenomena.values(), key=lambda p: (p.order, p.id)):
        seen = coverage.read(page.reads.values())
        children = []
        if page.file.with_name("notebook.py").is_file():
            title = f"{page.title} notebook"
            children = [add("notebook", page.id, title, seen)]
        place(add("phenomenon", page.id, page.title, seen, children=children), seen)
    for notebook in decls.notebooks.values():
        seen = coverage.read((id,) for id in notebook.reads)
        place(add("notebook", notebook.id, notebook.title, seen), seen)

    groups = {}
    for id, platform in decls.platforms.items():
        seen = coverage.by_platform(id)
        children = placed[id]
        if platform.location != "ground":
            health = add("health", id, "State of health", seen, why=())
            children = [health, *children]
        kind = "satellite" if platform.location == "orbit" else "platform"
        key = add(kind, id, platform.name, seen, children=children)
        groups.setdefault((platform.group, platform.group_name), []).append((key, seen))
    roots = [
        add(
            "constellation",
            id,
            title,
            [s for _, seen in members for s in seen],
            children=[key for key, _ in members],
            why=(),
        )
        for (id, title), members in groups.items()
    ]
    return {"schema": 1, "nodes": list(nodes.values()), "roots": roots}


def resolve(tree: dict, kind: str, id: str) -> dict | None:
    """Find a node. Kinds that share a route, such as dataset and product, are equal."""
    key = _key(kind, id)
    return next((node for node in tree["nodes"] if node["key"] == key), None)


def _key(kind, id):
    return f"s/{id}/health" if kind == "health" else f"{_PREFIX.get(kind)}/{id}"


class _Coverage:
    """Which enabled platforms each dataset holds rows from."""

    def __init__(self, decls, lake, now):
        self.decls, self.lake, self.now = decls, lake, now
        self.ids = {
            name: p.id
            for p in decls.platforms.values()
            for name in (p.name, *p.aliases)
        }
        self.known = {}

    def of(self, id):
        if id not in self.known:
            self.known[id] = self._look(id)
        return self.known[id]

    def read(self, reads):
        """Of each list of fallbacks, the first with rows is the one in use."""
        chosen = (next(filter(None, map(self.of, ids)), []) for ids in reads)
        return [seen for rows in chosen for seen in rows]

    def by_platform(self, platform):
        ids = [*self.decls.datasets, *(f"derived/{p}" for p in self.decls.products)]
        return [s for id in ids for s in self.of(id) if s.platform == platform]

    def _look(self, id):
        info = self.lake.info(id)
        if info is None:
            return []
        dataset = self.decls.datasets.get(id)
        cadence = dataset.cadence if dataset else None
        health = dataset.health if dataset else None
        seen = []
        for name, facts in info.platforms.items():
            if facts["rows"] and name in self.ids:
                age = self.now - facts["last"]
                late = cadence is not None and age > _LATE * cadence
                # A predicted position is ahead of the clock.
                seconds = max(0, int(age.total_seconds()))
                seen.append(_Seen(id, self.ids[name], seconds, late, health))
        return seen


def _node(key, kind, id, title, seen, children, why):
    """`seen` decides state and age. `why` is what placed the node, by default `seen`."""
    fresh = seen
    if kind in ("satellite", "platform", "health", "constellation"):
        # A computed orbit never shows that a satellite is working. A statement by
        # its operator counts only when nothing it sent has been collected.
        measured = [s for s in seen if s.health not in ("modelled", "operator")]
        fresh = measured or [s for s in seen if s.health == "operator"]
    state = "empty"
    if fresh:
        state = "stale" if all(s.late for s in fresh) else "ok"
    return {
        "key": key,
        "kind": kind,
        "id": id,
        "title": title,
        # A constellation has no page of its own, only a place on the overview.
        "href": f"/#{id}" if kind == "constellation" else f"/{key}/",
        "state": state,
        "age_s": min((s.age for s in fresh), default=None),
        "children": list(children),
        "why": list(dict.fromkeys(s.dataset for s in (seen if why is None else why))),
    }
