"""Shared 2D computational geometry utilities (Shapely-backed)."""

from __future__ import annotations

import math
from shapely.geometry import Point, Polygon
from mep_agent.models import Column, Point2D, Room


def room_polygon(room: Room) -> Polygon:
    poly = Polygon(room.polygon)
    return poly if poly.is_valid else poly.buffer(0)


def column_polygons(columns: list[Column], clearance_m: float = 0.25) -> list[Polygon]:
    return [Polygon(c.polygon_coords).buffer(clearance_m) for c in columns]


def nudge_clear_of_columns(
    pt: tuple[float, float],
    room_poly: Polygon,
    col_polys: list[Polygon],
    step_m: float = 0.35,
) -> Point2D:
    """Shift a placement point slightly if it collides with a structural column buffer."""
    p = Point(pt)
    if not any(cp.contains(p) or cp.distance(p) < 0.05 for cp in col_polys):
        return Point2D(x=round(pt[0], 4), y=round(pt[1], 4))

    for radius_mult in (1, 2, 3, 4):
        r = step_m * radius_mult
        for deg in range(0, 360, 45):
            rad = math.radians(deg)
            cand = Point(pt[0] + r * math.cos(rad), pt[1] + r * math.sin(rad))
            if room_poly.contains(cand) and not any(cp.contains(cand) for cp in col_polys):
                return Point2D(x=round(cand.x, 4), y=round(cand.y, 4))

    return Point2D(x=round(pt[0], 4), y=round(pt[1], 4))


def generate_grid_points_in_room(
    room: Room,
    max_spacing_m: float,
    columns: list[Column],
    edge_margin_m: float = 0.6,
    col_clearance_m: float = 0.25,
) -> list[Point2D]:
    """Generate a uniform deterministic grid strictly inside a room polygon."""
    poly = room_polygon(room)
    minx, miny, maxx, maxy = poly.bounds
    w = max(0.1, maxx - minx)
    h = max(0.1, maxy - miny)

    nx = max(1, math.ceil(w / max_spacing_m))
    ny = max(1, math.ceil(h / max_spacing_m))

    dx = w / nx
    dy = h / ny
    col_polys = column_polygons(columns, clearance_m=col_clearance_m)

    points: list[Point2D] = []
    inset = poly.buffer(-min(edge_margin_m, min(w, h) * 0.15))
    check_poly = inset if (not inset.is_empty and inset.area > 0.1) else poly

    for ix in range(nx):
        for iy in range(ny):
            x = minx + (ix + 0.5) * dx
            y = miny + (iy + 0.5) * dy
            cand = Point(x, y)
            if check_poly.contains(cand):
                points.append(nudge_clear_of_columns((x, y), poly, col_polys))

    if not points:
        rep = poly.representative_point()
        points.append(nudge_clear_of_columns((rep.x, rep.y), poly, col_polys))
    return points


def generate_fixed_count_points(
    room: Room,
    count: int,
    columns: list[Column],
    col_clearance_m: float = 0.25,
) -> list[Point2D]:
    """Place an exact deterministic count of points evenly across a room."""
    if count <= 0:
        return []
    poly = room_polygon(room)
    if count == 1:
        rep = poly.representative_point()
        return [nudge_clear_of_columns((rep.x, rep.y), poly, column_polygons(columns, col_clearance_m))]

    minx, miny, maxx, maxy = poly.bounds
    w = max(0.1, maxx - minx)
    h = max(0.1, maxy - miny)
    aspect = w / h

    nx = max(1, round(math.sqrt(count * aspect)))
    ny = max(1, math.ceil(count / nx))
    dx, dy = w / nx, h / ny
    col_polys = column_polygons(columns, col_clearance_m)

    pts: list[Point2D] = []
    for ix in range(nx):
        for iy in range(ny):
            if len(pts) >= count:
                break
            x = minx + (ix + 0.5) * dx
            y = miny + (iy + 0.5) * dy
            cand = Point(x, y)
            if poly.contains(cand):
                pts.append(nudge_clear_of_columns((x, y), poly, col_polys))
    while len(pts) < count:
        rep = poly.representative_point()
        pts.append(nudge_clear_of_columns((rep.x, rep.y), poly, col_polys))
    return pts
