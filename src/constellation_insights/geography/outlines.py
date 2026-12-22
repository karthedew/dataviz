"""The area a group of observations covers, for maps that draw outlines."""


def hull(lat, lon) -> list[tuple[float, float]]:
    """Return the convex hull as (lat, lon), counterclockwise from the west.

    Longitudes continue past 180 degrees where a group crosses the antimeridian,
    so neighbouring vertices never jump around the world.
    """
    points = list(zip(lat, lon, strict=True))
    if not points:
        return []
    origin = points[0][1]
    ordered = sorted({(origin + (x - origin + 180) % 360 - 180, y) for y, x in points})
    if len(ordered) < 3:
        return [(y, x) for x, y in ordered]
    west_to_east, back = _chain(ordered), _chain(reversed(ordered))
    return [(y, x) for x, y in west_to_east[:-1] + back[:-1]]


def _chain(points):
    """One side of the hull. Drop every vertex that doesn't turn left."""
    side = []
    for x, y in points:
        while len(side) > 1:
            (x0, y0), (x1, y1) = side[-2:]
            if (x1 - x0) * (y - y0) > (y1 - y0) * (x - x0):
                break
            side.pop()
        side.append((x, y))
    return side
