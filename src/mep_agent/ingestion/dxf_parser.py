"""DXF architectural drawing parser using ezdxf."""

from __future__ import annotations

import re
from pathlib import Path
import ezdxf
from shapely.geometry import Point, Polygon, MultiPoint

from mep_agent.models import Column, Point2D, SpatialModel, WallSegment
from mep_agent.ingestion.normalizer import build_room_from_polygon


# Layer matching rules (case-insensitive)
_ROOM_LAYER_RE = re.compile(r"(room|area|space|zone|bound|a-area|a-room)", re.I)
_PLATE_LAYER_RE = re.compile(r"(floor|plate|slab|outline|footprint|ext|a-slab|a-flor)", re.I)
_WALL_LAYER_RE = re.compile(r"(wall|partition|a-wall)", re.I)
_FIRE_WALL_RE = re.compile(r"(fire|rated|shaft|stair|core|2hr|120)", re.I)
_COL_LAYER_RE = re.compile(r"(col|column|s-col|struct|pillar)", re.I)
_TEXT_LAYER_RE = re.compile(r"(text|label|anno|room|tag|name|a-anno)", re.I)

# DXF INSUNITS mapping to meters
_INSUNITS_TO_M: dict[int, tuple[float, str]] = {
    1: (0.0254, "in"),
    2: (0.3048, "ft"),
    4: (0.001, "mm"),
    5: (0.01, "cm"),
    6: (1.0, "m"),
}


def _detect_scale_to_m(doc: ezdxf.document.Drawing, raw_points: list[tuple[float, float]]) -> tuple[float, str]:
    insunits = int(doc.header.get("$INSUNITS", 0) or 0)
    if insunits in _INSUNITS_TO_M:
        return _INSUNITS_TO_M[insunits]
    if not raw_points:
        return 1.0, "m"
    xs = [p[0] for p in raw_points]
    ys = [p[1] for p in raw_points]
    span = max(max(xs) - min(xs), max(ys) - min(ys))
    # Heuristic: buildings > 400 units across are almost certainly in mm
    if span > 400.0:
        return 0.001, "mm"
    return 1.0, "m"


def _lwpoly_coords(entity) -> list[tuple[float, float]]:
    return [(float(p[0]), float(p[1])) for p in entity.get_points("xy")]


def parse_dxf(
    path: str | Path,
    default_floor_to_floor_m: float = 4.2,
    default_beam_depth_m: float = 0.45,
    default_slab_thickness_m: float = 0.2,
    default_ceiling_height_m: float = 3.0,
) -> SpatialModel:
    """Parse an architectural DXF into a normalized metric SpatialModel."""
    dxf_path = Path(path)
    doc = ezdxf.readfile(str(dxf_path))
    msp = doc.modelspace()

    # First pass: gather raw points to infer unit scale if $INSUNITS is unset
    raw_points: list[tuple[float, float]] = []
    for e in msp:
        dxftype = e.dxftype()
        if dxftype == "LWPOLYLINE":
            raw_points.extend(_lwpoly_coords(e))
        elif dxftype == "LINE":
            raw_points.append((float(e.dxf.start.x), float(e.dxf.start.y)))
            raw_points.append((float(e.dxf.end.x), float(e.dxf.end.y)))

    scale, orig_unit = _detect_scale_to_m(doc, raw_points)

    def sc(pt: tuple[float, float]) -> tuple[float, float]:
        return (round(pt[0] * scale, 4), round(pt[1] * scale, 4))

    texts: list[tuple[Point, str, str]] = []
    candidate_room_polys: list[tuple[str, list[tuple[float, float]]]] = []
    floor_plate_candidates: list[list[tuple[float, float]]] = []
    walls: list[WallSegment] = []
    columns: list[Column] = []
    notes: list[str] = []

    wall_idx = 1
    col_idx = 1

    for e in msp:
        dxftype = e.dxftype()
        layer = str(e.dxf.layer)

        if dxftype in ("TEXT", "MTEXT"):
            content = e.dxf.text if dxftype == "TEXT" else e.text
            # Strip basic MTEXT formatting codes like \P, \f...;
            clean = content.replace("\\P", "\n").replace("{", "").replace("}", "")
            clean = re.sub(r"\\[A-Za-z][^;]*;", "", clean).strip()
            if not clean:
                continue
            pos = e.dxf.insert
            pt = Point(pos.x * scale, pos.y * scale)
            texts.append((pt, clean, layer))
            if not _TEXT_LAYER_RE.search(layer):
                notes.append(clean)
            continue

        if dxftype == "LWPOLYLINE":
            pts = [sc(p) for p in _lwpoly_coords(e)]
            is_closed = bool(e.closed) or (len(pts) >= 3 and pts[0] == pts[-1])
            if len(pts) >= 2 and pts[0] == pts[-1]:
                pts = pts[:-1]
            if len(pts) < 2:
                continue

            if is_closed and len(pts) >= 3:
                poly = Polygon(pts)
                if _COL_LAYER_RE.search(layer) and 0.04 <= poly.area <= 4.0:
                    minx, miny, maxx, maxy = poly.bounds
                    c = poly.centroid
                    columns.append(
                        Column(
                            id=f"C-{col_idx:03d}",
                            center=Point2D(x=round(c.x, 4), y=round(c.y, 4)),
                            width_m=round(maxx - minx, 3),
                            depth_m=round(maxy - miny, 3),
                            layer=layer,
                        )
                    )
                    col_idx += 1
                elif _PLATE_LAYER_RE.search(layer):
                    floor_plate_candidates.append(pts)
                elif _ROOM_LAYER_RE.search(layer):
                    candidate_room_polys.append((layer, pts))
                elif not _WALL_LAYER_RE.search(layer) and poly.area >= 2.0:
                    # Fallback for unlayered closed rectangles representing rooms
                    candidate_room_polys.append((layer, pts))
                else:
                    # Treat closed wall polyline edges as wall segments
                    is_fire = bool(_FIRE_WALL_RE.search(layer))
                    for i in range(len(pts)):
                        a, b = pts[i], pts[(i + 1) % len(pts)]
                        walls.append(
                            WallSegment(
                                id=f"W-{wall_idx:03d}",
                                start=Point2D(x=a[0], y=a[1]),
                                end=Point2D(x=b[0], y=b[1]),
                                is_fire_rated=is_fire,
                                layer=layer,
                            )
                        )
                        wall_idx += 1
            elif _WALL_LAYER_RE.search(layer):
                is_fire = bool(_FIRE_WALL_RE.search(layer))
                for i in range(len(pts) - 1):
                    walls.append(
                        WallSegment(
                            id=f"W-{wall_idx:03d}",
                            start=Point2D(x=pts[i][0], y=pts[i][1]),
                            end=Point2D(x=pts[i + 1][0], y=pts[i + 1][1]),
                            is_fire_rated=is_fire,
                            layer=layer,
                        )
                    )
                    wall_idx += 1
            continue

        if dxftype == "LINE":
            p1 = sc((float(e.dxf.start.x), float(e.dxf.start.y)))
            p2 = sc((float(e.dxf.end.x), float(e.dxf.end.y)))
            if _WALL_LAYER_RE.search(layer) or layer == "0":
                walls.append(
                    WallSegment(
                        id=f"W-{wall_idx:03d}",
                        start=Point2D(x=p1[0], y=p1[1]),
                        end=Point2D(x=p2[0], y=p2[1]),
                        is_fire_rated=bool(_FIRE_WALL_RE.search(layer)),
                        layer=layer,
                    )
                )
                wall_idx += 1
            continue

        if dxftype == "INSERT" and _COL_LAYER_RE.search(layer):
            ins = e.dxf.insert
            columns.append(
                Column(
                    id=f"C-{col_idx:03d}",
                    center=Point2D(x=round(ins.x * scale, 4), y=round(ins.y * scale, 4)),
                    width_m=0.5,
                    depth_m=0.5,
                    layer=layer,
                )
            )
            col_idx += 1

    # Build rooms by pairing each polygon with text points inside it
    rooms = []
    # Deduplicate/pick best floor plate
    floor_plate: list[tuple[float, float]] = []
    if floor_plate_candidates:
        best_plate = max(floor_plate_candidates, key=lambda c: Polygon(c).area)
        floor_plate = best_plate

    room_idx = 1
    for layer, coords in candidate_room_polys:
        poly = Polygon(coords)
        if not poly.is_valid:
            poly = poly.buffer(0)
        if poly.is_empty or poly.area < 0.5:
            continue
        # If no explicit floor plate, skip giant duplicate plate poly if it wraps everything
        matched_labels: list[str] = []
        for pt, txt, _ in texts:
            if poly.contains(pt) or poly.boundary.distance(pt) < 0.05:
                matched_labels.append(txt)
        label = " | ".join(matched_labels) if matched_labels else f"Room {room_idx}"
        room = build_room_from_polygon(
            room_id=f"R-{room_idx:03d}",
            name=label,
            coords=coords,
            source_layer=layer,
            default_f2f_m=default_floor_to_floor_m,
            default_slab_m=default_slab_thickness_m,
            default_beam_m=default_beam_depth_m,
            default_ch_m=default_ceiling_height_m,
        )
        if room is not None:
            rooms.append(room)
            room_idx += 1

    # Check if floor_plate is missing; derive convex hull from rooms & walls
    if not floor_plate:
        all_pts: list[tuple[float, float]] = []
        for r in rooms:
            all_pts.extend(r.polygon)
        for w in walls:
            all_pts.append(w.start.as_tuple())
            all_pts.append(w.end.as_tuple())
        if len(all_pts) >= 3:
            hull = MultiPoint(all_pts).convex_hull
            if hull.geom_type == "Polygon":
                floor_plate = [(round(x, 4), round(y, 4)) for x, y in list(hull.exterior.coords)[:-1]]

    # Filter out any room identical to the floor plate if multiple rooms exist inside it
    if len(rooms) > 1 and floor_plate:
        fp_area = Polygon(floor_plate).area
        filtered = [r for r in rooms if not (abs(r.area_m2 - fp_area) / max(fp_area, 1.0) < 0.02 and len(rooms) > 1)]
        if filtered:
            rooms = filtered

    # Floor name heuristic from text annotations
    floor_name = "LEVEL-1"
    for _, txt, _ in texts:
        if m := re.search(r"\b(BASEMENT\s*\d*|GROUND\s*FLOOR|LEVEL[\s\-]*\d+|TERRACE\s*FLOOR|REFUGE\s*FLOOR|FLOOR[\s\-]*\d+)\b", txt, re.I):
            floor_name = m.group(1).upper().replace(" ", "-")
            break

    return SpatialModel(
        source_file=str(dxf_path),
        source_format="dxf",
        units_original=orig_unit,
        scale_factor_to_m=scale,
        floor_plate=floor_plate,
        floor_name=floor_name,
        default_floor_to_floor_m=default_floor_to_floor_m,
        default_slab_thickness_m=default_slab_thickness_m,
        default_beam_depth_m=default_beam_depth_m,
        default_ceiling_height_m=default_ceiling_height_m,
        rooms=rooms,
        walls=walls,
        columns=columns,
        notes=notes[:25],
    )
