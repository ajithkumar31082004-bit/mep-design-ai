"""Automated DXF layout writer preserving input architectural layers, importing real reference blocks, and rendering clean non-overlapping legends."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import ezdxf
from ezdxf.addons import Importer
from ezdxf.enums import TextEntityAlignment
from ezdxf.math import Matrix44

from mep_agent.drafting.blocks import register_mep_blocks
from mep_agent.drafting.layers import ensure_linetypes_and_layers
from mep_agent.models import Discipline, DuctSegment, MEPDesignOutput
from mep_agent.standards.extractor import CANONICAL_BLOCK_MAP


_LEGEND_DESCRIPTIONS: dict[str, tuple[str, str]] = {
    "SUPPLY_DIFFUSER": ("SD", "4-Way Supply Air Diffuser"),
    "RETURN_GRILLE": ("RG", "Return Air Grille / Relief"),
    "MOTORIZED_FIRE_DAMPER": ("MFD", "2-Hr Motorized Fire Damper"),
    "JET_FAN": ("JF", "Basement Jet Fan (6/12 ACH)"),
    "AHU_UNIT": ("AHU", "Air Handling Unit"),
    "PRESSURIZATION_FAN": ("SPF", "Stair Pressurization (50 Pa)"),
    "EXHAUST_FAN": ("TEF/EXF", "Mandatory Local Exhaust Fan"),
    "SMOKE_DETECTOR": ("SD-FA", "IS 2189 Optical Smoke Detector"),
    "HEAT_DETECTOR": ("HD", "IS 2189 Heat Detector"),
    "BEAM_DETECTOR": ("OBD", "IS 2189 Optical Beam Detector"),
    "SPRINKLER_HEAD": ("SPR", "IS 15105 Sprinkler Head"),
    "MCP": ("MCP", "Manual Call Point (<=30m)"),
    "EXTINGUISHER": ("EXT", "IS 2190 ABC/CO2 Extinguisher"),
    "EXIT_SIGN": ("EXIT", "Illuminated Exit Sign (3h)"),
    "LIGHT_FIXTURE_600": ("L-600", "600x600 LED Panel (36W)"),
    "LIGHT_DOWNLIGHT": ("DL", "Recessed LED Downlight (15W)"),
    "LIGHT_INDUSTRIAL": ("LB", "Linear/WP LED Batten"),
    "SWITCH_1GANG": ("SW", "Wall Lighting Switch (1.2m)"),
    "DB_PANEL": ("PNL", "MDB-01 / HVAC-MCC / ESS-FS-PNL"),
    "SOLAR_PV_PANEL": ("PV", "550 Wp Solar PV Module"),
    "PLUMBING_RISER": ("PL-SH", "Vertical Shaft Riser (CW/HW/SW/RW)"),
    "WC_FIXTURE": ("WC", "Water Closet (3 WSFU / 4 DFU)"),
    "WASH_BASIN": ("WHB", "Wash Basin / Sink"),
    "FLOOR_TRAP": ("FT", "Floor / Nahani Trap (2 DFU)"),
}


def _import_blocks_library(
    doc: ezdxf.document.Drawing,
    blocks_library_path: Path | None,
) -> set[str]:
    """Import real block definitions from `mep_blocks.dxf` when available."""
    imported: set[str] = set()
    if blocks_library_path is None or not blocks_library_path.exists():
        return imported
    try:
        lib_doc = ezdxf.readfile(str(blocks_library_path))
        names = [
            b.name for b in lib_doc.blocks
            if not b.name.startswith("*") and not b.name.startswith("_") and b.name not in doc.blocks
        ]
        if names:
            importer = Importer(lib_doc, doc)
            importer.import_blocks(names)
            importer.finalize()
            imported.update(names)
    except Exception:
        pass
    return imported


def _resolve_block_name(canonical_name: str, doc: ezdxf.document.Drawing, reference_profile: dict[str, Any] | None) -> str:
    """Prefer real extracted block mapped by semantic role when present in doc.blocks."""
    if reference_profile:
        role = CANONICAL_BLOCK_MAP.get(canonical_name)
        role_map = reference_profile.get("block_role_map", {})
        mapped = role_map.get(role) if role else None
        if mapped and mapped in doc.blocks:
            return mapped
    return canonical_name


def _import_architectural_base(doc: ezdxf.document.Drawing, source_path: Path, scale_to_m: float) -> bool:
    """Copy original architectural base layers & modelspace entities untouched."""
    if not source_path.exists() or source_path.suffix.lower() != ".dxf":
        return False
    try:
        src_doc = ezdxf.readfile(str(source_path))
        importer = Importer(src_doc, doc)
        existing_handles = {e.dxf.handle for e in doc.modelspace()}
        importer.import_modelspace()
        importer.finalize()
        if abs(scale_to_m - 1.0) > 1e-6:
            mat = Matrix44.scale(scale_to_m, scale_to_m, scale_to_m)
            for e in doc.modelspace():
                if e.dxf.handle not in existing_handles:
                    try:
                        e.transform(mat)
                    except Exception:
                        continue
        return True
    except Exception:
        return False


def _add_rect_duct(msp, duct: DuctSegment, duct_text_h: float = 0.20) -> None:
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

    mx = (duct.start.x + duct.end.x) / 2.0
    my = (duct.start.y + duct.end.y) / 2.0 + half_w + 0.18
    anno_layer = "M-HVAC-ANNO" if duct.service != "exhaust" else "M-EXH-DUCT"
    msp.add_text(
        duct.tag,
        dxfattribs={"layer": anno_layer, "height": duct_text_h},
    ).set_placement((mx, my), align=TextEntityAlignment.MIDDLE_CENTER)


def _anno_layer_for(discipline: Discipline) -> str:
    return {
        Discipline.HVAC: "M-HVAC-ANNO",
        Discipline.FIRE: "F-ANNO",
        Discipline.ELECTRICAL: "E-ANNO",
        Discipline.PLUMBING: "P-ANNO",
    }.get(discipline, "A-ANNO-TEXT")


def _draw_legend(
    doc: ezdxf.document.Drawing,
    msp,
    design: MEPDesignOutput,
    active_disciplines: list[Discipline],
    reference_profile: dict[str, Any] | None,
) -> None:
    """Render a clean, non-overlapping legend table strictly to the right of the floor plate."""
    # Collect unique (discipline, block_name, layer) used in active scopes
    seen: list[tuple[Discipline, str, str]] = []
    seen_keys: set[tuple[str, str]] = set()
    for disc in active_disciplines:
        res = design.results.get(disc)
        if not res:
            continue
        for blk in res.blocks:
            key = (blk.block_name, blk.layer)
            if key not in seen_keys:
                seen_keys.add(key)
                seen.append((disc, blk.block_name, blk.layer))

    if not seen:
        return

    # Ensure legend layer exists
    if "G-LEGEND" not in doc.layers:
        doc.layers.add("G-LEGEND", color=7, linetype="CONTINUOUS", lineweight=25)

    # Determine bounding box strictly outside floor plate & rooms
    all_pts: list[tuple[float, float]] = list(design.spatial_model.floor_plate)
    for r in design.spatial_model.rooms:
        all_pts.extend(r.polygon)
    if all_pts:
        maxx = max(p[0] for p in all_pts)
        maxy = max(p[1] for p in all_pts)
    else:
        maxx, maxy = 36.0, 24.0

    ox = maxx + 4.0
    oy = maxy
    row_h = 1.05
    col_widths = (1.6, 2.0, 3.3, 6.6)
    table_w = sum(col_widths)
    header_h = 1.0

    total_h = header_h + 0.8 + len(seen) * row_h + 0.6
    # Outer frame
    msp.add_lwpolyline(
        [(ox, oy), (ox + table_w, oy), (ox + table_w, oy - total_h), (ox, oy - total_h)],
        close=True,
        dxfattribs={"layer": "G-LEGEND"},
    )
    # Title bar
    title_h = 0.42
    if reference_profile:
        title_h = float(reference_profile.get("annotations", {}).get("text_heights_m", {}).get("legend_title", 0.42))
    scope_label = " / ".join(d.value.upper() for d in active_disciplines)
    msp.add_text(
        f"MEP LEGEND - {scope_label}",
        dxfattribs={"layer": "G-LEGEND", "height": title_h},
    ).set_placement((ox + table_w / 2.0, oy - header_h / 2.0), align=TextEntityAlignment.MIDDLE_CENTER)
    msp.add_line((ox, oy - header_h), (ox + table_w, oy - header_h), dxfattribs={"layer": "G-LEGEND"})

    # Column headers
    y_col_hdr = oy - header_h - 0.4
    headers = ("SYMBOL", "CODE", "LAYER", "DESCRIPTION")
    cx = ox
    for hdr, cw in zip(headers, col_widths):
        msp.add_text(
            hdr,
            dxfattribs={"layer": "G-LEGEND", "height": 0.22},
        ).set_placement((cx + cw / 2.0, y_col_hdr), align=TextEntityAlignment.MIDDLE_CENTER)
        cx += cw
    y_cursor = oy - header_h - 0.8
    msp.add_line((ox, y_cursor), (ox + table_w, y_cursor), dxfattribs={"layer": "G-LEGEND"})

    for disc, canon_name, layer_name in seen:
        ymid = y_cursor - row_h / 2.0
        actual_blk = _resolve_block_name(canon_name, doc, reference_profile)
        scale_preview = 0.35 if canon_name == "SOLAR_PV_PANEL" else (0.28 if canon_name == "AHU_UNIT" else 0.7)
        if actual_blk in doc.blocks:
            msp.add_blockref(
                actual_blk,
                (ox + col_widths[0] / 2.0, ymid),
                dxfattribs={"layer": layer_name, "xscale": scale_preview, "yscale": scale_preview},
            )
        code, desc = _LEGEND_DESCRIPTIONS.get(canon_name, (canon_name[:6], canon_name.replace("_", " ").title()))
        c1x = ox + col_widths[0]
        c2x = c1x + col_widths[1]
        c3x = c2x + col_widths[2]
        msp.add_text(code, dxfattribs={"layer": "G-LEGEND", "height": 0.19}).set_placement((c1x + col_widths[1] / 2.0, ymid), align=TextEntityAlignment.MIDDLE_CENTER)
        msp.add_text(layer_name, dxfattribs={"layer": "G-LEGEND", "height": 0.17}).set_placement((c2x + col_widths[2] / 2.0, ymid), align=TextEntityAlignment.MIDDLE_CENTER)
        msp.add_text(f"[{disc.value.upper()}] {desc}", dxfattribs={"layer": "G-LEGEND", "height": 0.17}).set_placement((c3x + 0.25, ymid), align=TextEntityAlignment.MIDDLE_LEFT)
        y_cursor -= row_h
        msp.add_line((ox, y_cursor), (ox + table_w, y_cursor), dxfattribs={"layer": "G-LEGEND"})

    # Add ATE-style PIPE LEGEND (25Ø-150Ø) when Fire or Plumbing is active
    if Discipline.FIRE in active_disciplines or Discipline.PLUMBING in active_disciplines:
        pipe_dias = (reference_profile or {}).get("annotations", {}).get("legend_conventions", {}).get(
            "pipe_legend_diameters_mm", [25, 32, 40, 50, 65, 80, 100, 150]
        )
        py = y_cursor - 0.9
        pw = 5.2
        prh = 0.55
        ptot = 0.75 + len(pipe_dias) * prh
        msp.add_lwpolyline([(ox, py), (ox + pw, py), (ox + pw, py - ptot), (ox, py - ptot)], close=True, dxfattribs={"layer": "G-LEGEND"})
        msp.add_text("PIPE LEGEND", dxfattribs={"layer": "G-LEGEND", "height": 0.24}).set_placement((ox + pw / 2.0, py - 0.375), align=TextEntityAlignment.MIDDLE_CENTER)
        msp.add_line((ox, py - 0.75), (ox + pw, py - 0.75), dxfattribs={"layer": "G-LEGEND"})
        cy = py - 0.75
        for dia in pipe_dias:
            ym = cy - prh / 2.0
            msp.add_text(f"{dia}Ø", dxfattribs={"layer": "G-LEGEND", "height": 0.18}).set_placement((ox + 0.9, ym), align=TextEntityAlignment.MIDDLE_CENTER)
            msp.add_line((ox + 1.9, ym), (ox + pw - 0.4, ym), dxfattribs={"layer": "F-SPRK-PIPE" if Discipline.FIRE in active_disciplines else "P-DOMW-PIPE"})
            cy -= prh
            msp.add_line((ox, cy), (ox + pw, cy), dxfattribs={"layer": "G-LEGEND"})


def write_mep_dxf(
    design: MEPDesignOutput,
    output_path: str | Path,
    disciplines: list[Discipline] | None = None,
    reference_profile: dict[str, Any] | None = None,
    blocks_library_path: str | Path | None = None,
    include_legend: bool = True,
) -> Path:
    """Export coordinated (or single-discipline) MEP design to a layered R2018 DXF."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    doc = ezdxf.new(dxfversion="R2018")
    doc.header["$INSUNITS"] = 6  # Meters

    # 1. Preserve original architectural base layers untouched when input is DXF
    spatial = design.spatial_model
    base_imported = _import_architectural_base(doc, Path(spatial.source_file), spatial.scale_factor_to_m)

    # 2. Ensure MEP layers (applying reference profile colors/linetypes/lineweights)
    ensure_linetypes_and_layers(doc, reference_profile=reference_profile)

    # 3. Import real reference block library first, then register fallback blocks for any missing role
    lib_path = Path(blocks_library_path) if blocks_library_path else (
        Path(reference_profile["blocks_library_dxf"]) if reference_profile and reference_profile.get("blocks_library_dxf") else None
    )
    _import_blocks_library(doc, lib_path)
    register_mep_blocks(doc)

    msp = doc.modelspace()
    text_heights = (reference_profile or {}).get("annotations", {}).get("text_heights_m", {})
    duct_text_h = float(text_heights.get("duct_tag", 0.20))
    device_text_h = float(text_heights.get("device_tag", 0.13))
    pipe_text_h = float(text_heights.get("pipe_tag", 0.16))

    # Fallback architectural underlay (for PDF inputs or unreadable DXF base)
    if not base_imported:
        if spatial.floor_plate:
            msp.add_lwpolyline(spatial.floor_plate, close=True, dxfattribs={"layer": "A-FLOR-OUTL"})
        for wall in spatial.walls:
            msp.add_line(wall.start.as_tuple(), wall.end.as_tuple(), dxfattribs={"layer": "A-WALL"})
        for col in spatial.columns:
            msp.add_lwpolyline(col.polygon_coords, close=True, dxfattribs={"layer": "S-COLS"})
        for room in spatial.rooms:
            msp.add_lwpolyline(room.polygon, close=True, dxfattribs={"layer": "A-ROOM"})
            msp.add_text(
                f"{room.name} ({room.area_m2:.1f} m2)",
                dxfattribs={"layer": "A-ANNO-TEXT", "height": float(text_heights.get("room_label", 0.28))},
            ).set_placement(room.centroid.as_tuple(), align=TextEntityAlignment.MIDDLE_CENTER)

    # 4. MEP Discipline outputs
    active_disciplines = [d for d in (disciplines or list(design.results.keys())) if d in design.results]
    for discipline in active_disciplines:
        res = design.results[discipline]
        anno_layer = _anno_layer_for(discipline)

        for duct in res.ducts:
            _add_rect_duct(msp, duct, duct_text_h=duct_text_h)

        for run in res.linear_runs:
            pts = [p.as_tuple() for p in run.points]
            if len(pts) < 2:
                continue
            close = len(pts) >= 4 and pts[0] == pts[-1]
            msp.add_lwpolyline(pts, close=close, dxfattribs={"layer": run.layer})
            if run.tag and run.service != "lighting_conduit":
                mid = pts[len(pts) // 2]
                msp.add_text(
                    run.tag,
                    dxfattribs={"layer": anno_layer, "height": pipe_text_h},
                ).set_placement((mid[0], mid[1] + 0.15), align=TextEntityAlignment.MIDDLE_CENTER)

        for blk in res.blocks:
            actual_name = _resolve_block_name(blk.block_name, doc, reference_profile)
            if actual_name not in doc.blocks:
                actual_name = blk.block_name
            msp.add_blockref(
                actual_name,
                blk.position.as_tuple(),
                dxfattribs={"layer": blk.layer, "rotation": blk.rotation_deg},
            )
            if blk.tag and blk.block_name not in ("SOLAR_PV_PANEL", "LIGHT_FIXTURE_600", "LIGHT_DOWNLIGHT", "LIGHT_INDUSTRIAL"):
                msp.add_text(
                    blk.tag,
                    dxfattribs={"layer": anno_layer, "height": device_text_h},
                ).set_placement(
                    (blk.position.x, blk.position.y - 0.36),
                    align=TextEntityAlignment.TOP_CENTER,
                )

    # 5. Non-overlapping legend outside floor plate
    if include_legend:
        _draw_legend(doc, msp, design, active_disciplines, reference_profile)

    doc.saveas(str(out))
    return out
