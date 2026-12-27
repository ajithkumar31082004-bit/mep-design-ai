"""Generate realistic sample architectural DXF and PDF floor plans for testing & demos."""

from __future__ import annotations

from pathlib import Path
import ezdxf
from ezdxf.enums import TextEntityAlignment
import pymupdf


# Shared realistic commercial building ground/podium layout (40 m x 24 m)
_SAMPLE_ROOMS: list[tuple[str, float, float, float, float]] = [
    ("DOUBLE HEIGHT LOBBY CH=6.8m F2F=8.0m", 0.0, 0.0, 12.0, 10.0),
    ("OPEN PLAN OFFICE", 12.0, 0.0, 28.0, 10.0),
    ("CONFERENCE ROOM", 28.0, 0.0, 36.0, 6.0),
    ("PANTRY", 28.0, 6.0, 36.0, 10.0),
    ("CORRIDOR", 0.0, 10.0, 36.0, 12.5),
    ("STAIRCASE", 0.0, 12.5, 4.5, 18.0),
    ("LIFT CORE", 4.5, 12.5, 9.0, 18.0),
    ("PLUMBING SHAFT", 9.0, 12.5, 11.0, 15.0),
    ("TOILET", 9.0, 15.0, 14.0, 18.0),
    ("AHU ROOM", 11.0, 12.5, 16.0, 15.0),
    ("ELECTRICAL ROOM", 14.0, 15.0, 19.0, 18.0),
    ("SERVER ROOM", 16.0, 12.5, 21.0, 15.0),
    ("STP ROOM", 19.0, 15.0, 24.0, 18.0),
    ("PUMP ROOM", 24.0, 15.0, 29.0, 18.0),
    ("EV CHARGING BAY", 21.0, 12.5, 36.0, 15.0),
    ("REFUGE FLOOR", 29.0, 15.0, 36.0, 18.0),
    ("BASEMENT PARKING", 0.0, 18.0, 22.0, 24.0),
    ("TERRACE ROOFTOP", 22.0, 18.0, 36.0, 24.0),
]

_SAMPLE_COLUMNS: list[tuple[float, float]] = [
    (6.0, 5.0), (12.0, 5.0), (20.0, 5.0), (28.0, 5.0),
    (6.0, 10.0), (18.0, 10.0), (28.0, 10.0),
    (6.0, 18.0), (18.0, 18.0), (28.0, 18.0),
]


def generate_sample_dxf(output_path: str | Path) -> Path:
    """Create a realistic architectural DXF floor plan in meters covering all MEP room types."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc = ezdxf.new(dxfversion="R2018")
    doc.header["$INSUNITS"] = 6  # Meters

    for name, color in [
        ("A-FLOR-OUTL", 7),
        ("A-ROOM", 8),
        ("A-WALL", 252),
        ("A-ANNO-TEXT", 7),
        ("S-COLS", 9),
    ]:
        if name not in doc.layers:
            doc.layers.add(name=name, color=color)

    msp = doc.modelspace()
    # Floor plate 36 m x 24 m
    msp.add_lwpolyline([(0.0, 0.0), (36.0, 0.0), (36.0, 24.0), (0.0, 24.0)], close=True, dxfattribs={"layer": "A-FLOR-OUTL"})

    for label, x0, y0, x1, y1 in _SAMPLE_ROOMS:
        msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs={"layer": "A-ROOM"})
        msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs={"layer": "A-WALL"})
        msp.add_text(
            label,
            dxfattribs={"layer": "A-ANNO-TEXT", "height": 0.35},
        ).set_placement(((x0 + x1) / 2.0, (y0 + y1) / 2.0), align=TextEntityAlignment.MIDDLE_CENTER)

    for cx, cy in _SAMPLE_COLUMNS:
        msp.add_lwpolyline(
            [(cx - 0.25, cy - 0.25), (cx + 0.25, cy - 0.25), (cx + 0.25, cy + 0.25), (cx - 0.25, cy + 0.25)],
            close=True,
            dxfattribs={"layer": "S-COLS"},
        )

    doc.saveas(str(out))
    return out


def generate_sample_pdf(output_path: str | Path) -> Path:
    """Create a vector architectural PDF floor plan at SCALE 1:100."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    # 1:100 scale: 1 m real = 10 mm on paper = 28.3465 pt
    scale = 28.3465
    margin = 40.0
    page_w = 36.0 * scale + 2 * margin
    page_h = 24.0 * scale + 2 * margin

    doc = pymupdf.open()
    page = doc.new_page(width=page_w, height=page_h)

    def to_pdf(x_m: float, y_m: float) -> tuple[float, float]:
        return (margin + x_m * scale, page_h - margin - y_m * scale)

    # Outer floor plate
    p0 = to_pdf(0.0, 24.0)
    p1 = to_pdf(36.0, 0.0)
    page.draw_rect(pymupdf.Rect(p0[0], p0[1], p1[0], p1[1]), color=(0, 0, 0), width=2.0)

    # Room rectangles & labels
    for label, x0, y0, x1, y1 in _SAMPLE_ROOMS:
        tl = to_pdf(x0, y1)
        br = to_pdf(x1, y0)
        rect = pymupdf.Rect(tl[0], tl[1], br[0], br[1])
        page.draw_rect(rect, color=(0.3, 0.3, 0.3), width=0.8)
        cx, cy = (tl[0] + br[0]) / 2.0, (tl[1] + br[1]) / 2.0
        page.insert_text((cx - 35, cy), label.split(" CH=")[0], fontsize=6.5, color=(0, 0, 0))

    # Filled structural columns
    for cx_m, cy_m in _SAMPLE_COLUMNS:
        tl = to_pdf(cx_m - 0.25, cy_m + 0.25)
        br = to_pdf(cx_m + 0.25, cy_m - 0.25)
        page.draw_rect(pymupdf.Rect(tl[0], tl[1], br[0], br[1]), color=(0.1, 0.1, 0.1), fill=(0.2, 0.2, 0.2))

    page.insert_text((margin, 24), "GROUND FLOOR PLAN - SCALE 1:100", fontsize=11, color=(0, 0, 0))
    doc.save(str(out))
    doc.close()
    return out
