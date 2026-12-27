"""Vector PDF architectural drawing parser using PyMuPDF (fitz)."""

from __future__ import annotations

import re
from pathlib import Path
import pymupdf  # PyMuPDF
from shapely.geometry import Point, Polygon, MultiPoint

from mep_agent.models import Column, Point2D, SpatialModel, WallSegment
from mep_agent.ingestion.normalizer import build_room_from_polygon


# Default PDF architectural scale if not specified in text:
# 1:100 on metric PDF => 1 pt = 1/72 in = 0.352778 mm on paper => 0.0352778 m real-world
_PT_TO_PAPER_M: float = 0.0254 / 72.0
_SCALE_RE = re.compile(r"\bSCALE\s*[:=]?\s*1\s*[:/]\s*(\d+)\b", re.I)


def parse_pdf(
    path: str | Path,
    scale_m_per_pt: float | None = None,
    page_index: int = 0,
    default_floor_to_floor_m: float = 4.2,
    default_beam_depth_m: float = 0.45,
    default_slab_thickness_m: float = 0.2,
    default_ceiling_height_m: float = 3.0,
) -> SpatialModel:
    """Parse a vector PDF floor plan into a normalized metric SpatialModel."""
    pdf_path = Path(path)
    doc = pymupdf.open(str(pdf_path))
    if len(doc) == 0:
        raise ValueError(f"PDF '{pdf_path}' has no pages.")
    page = doc[page_index]
    page_h = float(page.rect.height)

    # Extract text blocks & detect scale tag
    raw_texts: list[tuple[Point, str]] = []
    detected_scale = scale_m_per_pt
    full_text = page.get_text("text") or ""
    if detected_scale is None:
        if m := _SCALE_RE.search(full_text):
            ratio = float(m.group(1))
            detected_scale = _PT_TO_PAPER_M * ratio
        else:
            # Default 1:100 architectural scale
            detected_scale = _PT_TO_PAPER_M * 100.0

    def to_m(x_pt: float, y_pt: float) -> tuple[float, float]:
        # Flip PDF Y-axis (top-down) to CAD Y-axis (bottom-up)
        return (round(x_pt * detected_scale, 4), round((page_h - y_pt) * detected_scale, 4))

    text_dict = page.get_text("dict")
    for blk in text_dict.get("blocks", []):
        if blk.get("type") != 0:
            continue
        for line in blk.get("lines", []):
            spans_text = "".join(sp.get("text", "") for sp in line.get("spans", [])).strip()
            if not spans_text:
                continue
            bx0, by0, bx1, by1 = line.get("bbox", (0, 0, 0, 0))
            cx, cy = to_m((bx0 + bx1) / 2.0, (by0 + by1) / 2.0)
            raw_texts.append((Point(cx, cy), spans_text))

    # Extract vector rectangles & line segments
    room_rects: list[list[tuple[float, float]]] = []
    walls: list[WallSegment] = []
    columns: list[Column] = []
    wall_idx = 1
    col_idx = 1

    drawings = page.get_drawings()
    for d in drawings:
        rect = d.get("rect")
        fill = d.get("fill")
        items = d.get("items", [])

        # Closed rectangles
        if rect is not None and len(items) == 1 and items[0][0] == "re":
            p0 = to_m(rect.x0, rect.y1)
            p1 = to_m(rect.x1, rect.y0)
            minx, maxx = min(p0[0], p1[0]), max(p0[0], p1[0])
            miny, maxy = min(p0[1], p1[1]), max(p0[1], p1[1])
            w_m, h_m = maxx - minx, maxy - miny
            area_m2 = w_m * h_m
            if 0.04 <= area_m2 <= 2.25 and fill is not None and max(w_m, h_m) / max(min(w_m, h_m), 0.01) <= 3.0:
                columns.append(
                    Column(
                        id=f"C-{col_idx:03d}",
                        center=Point2D(x=round((minx + maxx) / 2.0, 4), y=round((miny + maxy) / 2.0, 4)),
                        width_m=round(w_m, 3),
                        depth_m=round(h_m, 3),
                        layer="PDF-COLS",
                    )
                )
                col_idx += 1
            elif area_m2 >= 1.5:
                room_rects.append([(minx, miny), (maxx, miny), (maxx, maxy), (minx, maxy)])
            continue

        # Individual line segments
        for item in items:
            if item[0] == "l":
                a = to_m(item[1].x, item[1].y)
                b = to_m(item[2].x, item[2].y)
                walls.append(
                    WallSegment(
                        id=f"W-{wall_idx:03d}",
                        start=Point2D(x=a[0], y=a[1]),
                        end=Point2D(x=b[0], y=b[1]),
                        layer="PDF-WALL",
                    )
                )
                wall_idx += 1

    # Largest rectangle that wraps others is likely the floor plate
    floor_plate: list[tuple[float, float]] = []
    rooms = []
    if room_rects:
        sorted_rects = sorted(room_rects, key=lambda r: Polygon(r).area, reverse=True)
        largest_poly = Polygon(sorted_rects[0])
        # Check if largest rectangle encloses at least 2 smaller rectangles
        enclosed_count = sum(1 for r in sorted_rects[1:] if largest_poly.contains(Polygon(r).centroid))
        if enclosed_count >= 2:
            floor_plate = sorted_rects[0]
            candidates = sorted_rects[1:]
        else:
            candidates = sorted_rects

        r_idx = 1
        for coords in candidates:
            poly = Polygon(coords)
            matched = [txt for pt, txt in raw_texts if poly.contains(pt)]
            if not matched and poly.area < 4.0:
                continue
            label = " | ".join(matched) if matched else f"Room {r_idx}"
            room = build_room_from_polygon(
                room_id=f"R-{r_idx:03d}",
                name=label,
                coords=coords,
                source_layer="PDF-ROOM",
                default_f2f_m=default_floor_to_floor_m,
                default_slab_m=default_slab_thickness_m,
                default_beam_m=default_beam_depth_m,
                default_ch_m=default_ceiling_height_m,
            )
            if room is not None:
                rooms.append(room)
                r_idx += 1

    if not floor_plate and rooms:
        all_pts = [pt for r in rooms for pt in r.polygon]
        hull = MultiPoint(all_pts).convex_hull
        if hull.geom_type == "Polygon":
            floor_plate = [(round(x, 4), round(y, 4)) for x, y in list(hull.exterior.coords)[:-1]]

    floor_name = "LEVEL-1"
    for _, txt in raw_texts:
        if m := re.search(r"\b(BASEMENT\s*\d*|GROUND\s*FLOOR|LEVEL[\s\-]*\d+|TERRACE\s*FLOOR|REFUGE\s*FLOOR)\b", txt, re.I):
            floor_name = m.group(1).upper().replace(" ", "-")
            break

    doc.close()
    return SpatialModel(
        source_file=str(pdf_path),
        source_format="pdf",
        units_original="pt",
        scale_factor_to_m=round(detected_scale, 6),
        floor_plate=floor_plate,
        floor_name=floor_name,
        default_floor_to_floor_m=default_floor_to_floor_m,
        default_slab_thickness_m=default_slab_thickness_m,
        default_beam_depth_m=default_beam_depth_m,
        default_ceiling_height_m=default_ceiling_height_m,
        rooms=rooms,
        walls=walls,
        columns=columns,
        notes=[f"PDF scale: {detected_scale:.6f} m/pt"],
    )
