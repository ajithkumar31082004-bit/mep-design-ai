"""Automated DXF layout writer with strict layers, blocks, double-line ducts, and deterministic tags."""

from __future__ import annotations

import math
from pathlib import Path
import ezdxf
from ezdxf.enums import TextEntityAlignment

from mep_agent.drafting.blocks import register_mep_blocks
from mep_agent.drafting.layers import ensure_linetypes_and_layers
from mep_agent.models import Discipline, DuctSegment, MEPDesignOutput


def _add_rect_duct(msp, duct: DuctSegment) -> None:
    """Draw a scaled rectangular duct outline (plan view width) + centerline + tag."""
    dx = duct.end.x - duct.start.x
    dy = duct.end.y - duct.start.y
    length = math.hypot(dx, dy)
    if length < 1e-3:
        return
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    half_w = min(duct.width_mm / 2000.0, 0.9)  # Keep plan visually crisp (meters)

    p1 = (duct.start.x + nx * half_w, duct.start.y + ny * half_w)
    p2 = (duct.end.x + nx * half_w, duct.end.y + ny * half_w)
    p3 = (duct.end.x - nx * half_w, duct.end.y - ny * half_w)
    p4 = (duct.start.x - nx * half_w, duct.start.y - ny * half_w)

    msp.add_lwpolyline([p1, p2, p3, p4], close=True, dxfattribs={"layer": duct.layer})
    msp.add_line(
        duct.start.as_tuple(),
        duct.end.as_tuple(),
        dxfattribs={"layer": duct.layer, "linetype": "CENTER"},
    )

    # Deterministic text tag centered on duct
    mx = (duct.start.x + duct.end.x) / 2.0
    my = (duct.start.y + duct.end.y) / 2.0 + half_w + 0.18
    anno_layer = "M-HVAC-ANNO" if duct.service != "exhaust" else "M-EXH-DUCT"
    msp.add_text(
        duct.tag,
        dxfattribs={"layer": anno_layer, "height": 0.22},
    ).set_placement((mx, my), align=TextEntityAlignment.MIDDLE_CENTER)


def _anno_layer_for(discipline: Discipline) -> str:
    return {
        Discipline.HVAC: "M-HVAC-ANNO",
        Discipline.FIRE: "F-ANNO",
        Discipline.ELECTRICAL: "E-ANNO",
        Discipline.PLUMBING: "P-ANNO",
    }.get(discipline, "A-ANNO-TEXT")


def write_mep_dxf(design: MEPDesignOutput, output_path: str | Path) -> Path:
    """Export the complete coordinated MEP design to a layered R2018 DXF file."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    doc = ezdxf.new(dxfversion="R2018")
    doc.header["$INSUNITS"] = 6  # Meters
    ensure_linetypes_and_layers(doc)
    register_mep_blocks(doc)

    msp = doc.modelspace()
    spatial = design.spatial_model

    # 1. Floor plate boundary
    if spatial.floor_plate:
        msp.add_lwpolyline(
            spatial.floor_plate,
            close=True,
            dxfattribs={"layer": "A-FLOR-OUTL"},
        )

    # 2. Architectural walls
    for wall in spatial.walls:
        msp.add_line(
            wall.start.as_tuple(),
            wall.end.as_tuple(),
            dxfattribs={"layer": "A-WALL"},
        )

    # 3. Structural columns
    for col in spatial.columns:
        msp.add_lwpolyline(
            col.polygon_coords,
            close=True,
            dxfattribs={"layer": "S-COLS"},
        )

    # 4. Room polygons & labels
    for room in spatial.rooms:
        msp.add_lwpolyline(
            room.polygon,
            close=True,
            dxfattribs={"layer": "A-ROOM"},
        )
        msp.add_text(
            f"{room.name} ({room.area_m2:.1f} m2)",
            dxfattribs={"layer": "A-ANNO-TEXT", "height": 0.28},
        ).set_placement(room.centroid.as_tuple(), align=TextEntityAlignment.MIDDLE_CENTER)

    # 5. MEP Discipline outputs
    for discipline, res in design.results.items():
        anno_layer = _anno_layer_for(discipline)

        for duct in res.ducts:
            _add_rect_duct(msp, duct)

        for run in res.linear_runs:
            pts = [p.as_tuple() for p in run.points]
            if len(pts) < 2:
                continue
            close = len(pts) >= 4 and pts[0] == pts[-1]
            msp.add_lwpolyline(pts, close=close, dxfattribs={"layer": run.layer})
            if run.tag:
                mid = pts[len(pts) // 2]
                msp.add_text(
                    run.tag,
                    dxfattribs={"layer": anno_layer, "height": 0.18},
                ).set_placement((mid[0], mid[1] + 0.15), align=TextEntityAlignment.MIDDLE_CENTER)

        for blk in res.blocks:
            msp.add_blockref(
                blk.block_name,
                blk.position.as_tuple(),
                dxfattribs={"layer": blk.layer, "rotation": blk.rotation_deg},
            )
            if blk.tag and blk.block_name != "SOLAR_PV_PANEL":
                msp.add_text(
                    blk.tag,
                    dxfattribs={"layer": anno_layer, "height": 0.14},
                ).set_placement(
                    (blk.position.x, blk.position.y - 0.36),
                    align=TextEntityAlignment.TOP_CENTER,
                )

    doc.saveas(str(out))
    return out
