"""DXF architectural drawing parser using ezdxf."""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any
import ezdxf
from shapely.geometry import LineString, MultiPoint, Point, Polygon
from shapely.ops import polygonize, unary_union

from mep_agent.models import Column, Point2D, SpatialModel, WallSegment
from mep_agent.ingestion.normalizer import build_room_from_polygon


# Default layer matching rules (case-insensitive)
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
_UNIT_NAME_TO_M: dict[str, float] = {
    "in": 0.0254,
    "ft": 0.3048,
    "mm": 0.001,
    "cm": 0.01,
    "m": 1.0,
}

_LAYER_ROLES = ("room", "floor_plate", "wall", "fire_wall", "column", "text", "ignore")


def load_layer_map(layer_map_path: str | Path | None) -> dict[str, list[re.Pattern[str]]]:
    """Load a JSON layer-mapping config into compiled case-insensitive regex lists.

    Expected JSON format (all keys optional):
        {
          "room": ["PTZ_BUILDING-1_ROOM.*", "A-AREA"],
          "floor_plate": ["OUTLINE"],
          "wall": ["WALL.*"],
          "fire_wall": ["FIRE_WALL.*"],
          "column": ["COL.*", "RCC_COL"],
          "text": ["TEXT.*"],
          "ignore": ["DIM.*", "HATCH.*", "TITLE.*"]
        }
    """
    compiled: dict[str, list[re.Pattern[str]]] = {}
    if layer_map_path is None:
        return compiled
    raw = json.loads(Path(layer_map_path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Layer map JSON must be an object mapping role -> list of layer regex patterns.")
    for role, patterns in raw.items():
        if role not in _LAYER_ROLES:
            raise ValueError(f"Unknown layer map role '{role}'. Expected one of {_LAYER_ROLES}.")
        if isinstance(patterns, str):
            patterns = [patterns]
        compiled[role] = [re.compile(p, re.I) for p in patterns]
    return compiled


def _matches_role(
    layer: str,
    role: str,
    default_re: re.Pattern[str] | None,
    layer_map: dict[str, list[re.Pattern[str]]],
) -> bool:
    if role in layer_map:
        return any(p.search(layer) for p in layer_map[role])
    return bool(default_re.search(layer)) if default_re is not None else False


def _detect_scale_to_m(
    doc: ezdxf.document.Drawing,
    raw_points: list[tuple[float, float]],
    units_override: str | None = None,
) -> tuple[float, str]:
    if units_override:
        u = units_override.lower().strip()
        if u not in _UNIT_NAME_TO_M:
            raise ValueError(f"Unsupported unit override '{units_override}'. Expected one of {list(_UNIT_NAME_TO_M)}.")
        return _UNIT_NAME_TO_M[u], u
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


def _clean_cad_text(content: str) -> str:
    clean = content.replace("\\P", "\n").replace("{", "").replace("}", "")
    clean = re.sub(r"\\[A-Za-z][^;]*;", "", clean).strip()
    return clean


def inspect_dxf(path: str | Path, units_override: str | None = None) -> dict[str, Any]:
    """Audit a DXF drawing's units, bounding box, layers, entity counts, and sample text."""
    dxf_path = Path(path)
    doc = ezdxf.readfile(str(dxf_path))
    msp = doc.modelspace()

    insunits = int(doc.header.get("$INSUNITS", 0) or 0)
    raw_points: list[tuple[float, float]] = []
    layer_entities: dict[str, Counter[str]] = {}
    sample_texts: list[dict[str, str]] = []

    for e in msp:
        dxftype = e.dxftype()
        layer = str(e.dxf.layer)
        layer_entities.setdefault(layer, Counter())[dxftype] += 1
        if dxftype == "LWPOLYLINE":
            raw_points.extend(_lwpoly_coords(e))
        elif dxftype == "LINE":
            raw_points.append((float(e.dxf.start.x), float(e.dxf.start.y)))
            raw_points.append((float(e.dxf.end.x), float(e.dxf.end.y)))
        elif dxftype in ("TEXT", "MTEXT") and len(sample_texts) < 40:
            raw = e.dxf.text if dxftype == "TEXT" else e.text
            cleaned = _clean_cad_text(raw)
            if cleaned:
                sample_texts.append({"layer": layer, "text": cleaned})

    scale, detected_unit = _detect_scale_to_m(doc, raw_points, units_override=units_override)
    if raw_points:
        xs = [p[0] for p in raw_points]
        ys = [p[1] for p in raw_points]
        raw_w, raw_h = max(xs) - min(xs), max(ys) - min(ys)
    else:
        raw_w, raw_h = 0.0, 0.0

    layers_summary = {
        layer: dict(counter.most_common())
        for layer, counter in sorted(layer_entities.items(), key=lambda kv: -sum(kv[1].values()))
    }

    return {
        "file": str(dxf_path),
        "dxf_version": doc.dxfversion,
        "insunits_header": insunits,
        "detected_unit": detected_unit,
        "scale_factor_to_m": scale,
        "raw_span": {"width": round(raw_w, 3), "height": round(raw_h, 3)},
        "metric_span_m": {"width_m": round(raw_w * scale, 3), "height_m": round(raw_h * scale, 3)},
        "layer_count": len(layers_summary),
        "layers": layers_summary,
        "sample_texts": sample_texts,
    }


def _polygonize_wall_rooms(walls: list[WallSegment]) -> list[tuple[str, list[tuple[float, float]]]]:
    """Fallback: reconstruct enclosed room polygons from open LINE/LWPOLYLINE wall segments."""
    segments: list[LineString] = []
    for w in walls:
        if w.start.x == w.end.x and w.start.y == w.end.y:
            continue
        segments.append(LineString([(w.start.x, w.start.y), (w.end.x, w.end.y)]))
    if len(segments) < 3:
        return []
    noded = unary_union(segments)
    faces = list(polygonize(noded))
    out: list[tuple[str, list[tuple[float, float]]]] = []
    for face in faces:
        if 1.0 <= face.area <= 2500.0:
            coords = [(round(x, 4), round(y, 4)) for x, y in list(face.exterior.coords)[:-1]]
            if len(coords) >= 3:
                out.append(("POLYGONIZED-WALL", coords))
    return out


def parse_dxf(
    path: str | Path,
    default_floor_to_floor_m: float = 4.2,
    default_beam_depth_m: float = 0.45,
    default_slab_thickness_m: float = 0.2,
    default_ceiling_height_m: float = 3.0,
    layer_map_path: str | Path | None = None,
    units_override: str | None = None,
) -> SpatialModel:
    """Parse an architectural DXF into a normalized metric SpatialModel."""
    dxf_path = Path(path)
    doc = ezdxf.readfile(str(dxf_path))
    msp = doc.modelspace()
    layer_map = load_layer_map(layer_map_path)

    # First pass: gather raw points to infer unit scale if $INSUNITS is unset
    raw_points: list[tuple[float, float]] = []
    for e in msp:
        dxftype = e.dxftype()
        layer = str(e.dxf.layer)
        if _matches_role(layer, "ignore", None, layer_map):
            continue
        if dxftype == "LWPOLYLINE":
            raw_points.extend(_lwpoly_coords(e))
        elif dxftype == "LINE":
            raw_points.append((float(e.dxf.start.x), float(e.dxf.start.y)))
            raw_points.append((float(e.dxf.end.x), float(e.dxf.end.y)))

    scale, orig_unit = _detect_scale_to_m(doc, raw_points, units_override=units_override)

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
        if _matches_role(layer, "ignore", None, layer_map):
            continue

        is_col_layer = _matches_role(layer, "column", _COL_LAYER_RE, layer_map)
        is_plate_layer = _matches_role(layer, "floor_plate", _PLATE_LAYER_RE, layer_map)
        is_room_layer = _matches_role(layer, "room", _ROOM_LAYER_RE, layer_map)
        is_wall_layer = _matches_role(layer, "wall", _WALL_LAYER_RE, layer_map)
        is_fire_wall = _matches_role(layer, "fire_wall", _FIRE_WALL_RE, layer_map)
        is_text_layer = _matches_role(layer, "text", _TEXT_LAYER_RE, layer_map)

        if dxftype in ("TEXT", "MTEXT"):
            content = e.dxf.text if dxftype == "TEXT" else e.text
            clean = _clean_cad_text(content)
            if not clean:
                continue
            pos = e.dxf.insert
            pt = Point(pos.x * scale, pos.y * scale)
            texts.append((pt, clean, layer))
            if not is_text_layer:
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
                if is_col_layer and 0.04 <= poly.area <= 4.0:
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
                elif is_plate_layer:
                    floor_plate_candidates.append(pts)
                elif is_room_layer:
                    candidate_room_polys.append((layer, pts))
                elif not is_wall_layer and poly.area >= 2.0:
                    # Fallback for unlayered closed rectangles representing rooms
                    candidate_room_polys.append((layer, pts))
                else:
                    for i in range(len(pts)):
                        a, b = pts[i], pts[(i + 1) % len(pts)]
                        walls.append(
                            WallSegment(
                                id=f"W-{wall_idx:03d}",
                                start=Point2D(x=a[0], y=a[1]),
                                end=Point2D(x=b[0], y=b[1]),
                                is_fire_rated=is_fire_wall,
                                layer=layer,
                            )
                        )
                        wall_idx += 1
            elif is_wall_layer or not is_col_layer:
                # Open LWPOLYLINE walls feed the polygonization fallback if closed rooms are absent
                if is_wall_layer:
                    for i in range(len(pts) - 1):
                        walls.append(
                            WallSegment(
                                id=f"W-{wall_idx:03d}",
                                start=Point2D(x=pts[i][0], y=pts[i][1]),
                                end=Point2D(x=pts[i + 1][0], y=pts[i + 1][1]),
                                is_fire_rated=is_fire_wall,
                                layer=layer,
                            )
                        )
                        wall_idx += 1
            continue

        if dxftype == "LINE":
            p1 = sc((float(e.dxf.start.x), float(e.dxf.start.y)))
            p2 = sc((float(e.dxf.end.x), float(e.dxf.end.y)))
            if is_wall_layer or layer == "0":
                walls.append(
                    WallSegment(
                        id=f"W-{wall_idx:03d}",
                        start=Point2D(x=p1[0], y=p1[1]),
                        end=Point2D(x=p2[0], y=p2[1]),
                        is_fire_rated=is_fire_wall,
                        layer=layer,
                    )
                )
                wall_idx += 1
            continue

        if dxftype == "INSERT" and is_col_layer:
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

    # Fallback: if no closed room polygons were found, polygonize open wall segments
    used_polygonize = False
    if not candidate_room_polys and walls:
        poly_rooms = _polygonize_wall_rooms(walls)
        if poly_rooms:
            candidate_room_polys = poly_rooms
            used_polygonize = True
            notes.append(f"Polygonized {len(poly_rooms)} enclosed room(s) from open LINE/LWPOLYLINE wall segments.")

    # Build rooms by pairing each polygon with text points inside it
    rooms = []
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
        if m := re.search(r"\b(BASEMENT\s*\d*|GROUND\s*FLOOR|LEVEL[\s\-]*\d+|TERRACE\s*FLOOR|REFUGE\s*FLOOR|FLOOR[\s\-]*\d+|TYPICAL\s*FLOOR)\b", txt, re.I):
            floor_name = m.group(1).upper().replace(" ", "-")
            break

    if used_polygonize:
        notes.append("Review room labels and layer mapping with `mep-agent inspect` if needed.")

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
