"""Deterministic Fire & Life Safety engineering engine.

Covers:
- IS 2189:2008 automatic detector spacing (smoke, heat, optical beam for double-height)
- IS 15105:2002 sprinkler hazard classification & head layout
- Manual Call Point (MCP) placement enforcing <= 30 m travel distance
- IS 2190 fire extinguisher distribution
- NBC 2016 Part 4 emergency exit signage layout
"""

from __future__ import annotations

import math
from mep_agent.geometry import generate_grid_points_in_room, room_polygon
from mep_agent.models import (
    Discipline,
    DisciplineResult,
    EquipmentItem,
    LinearRun,
    PlacedBlock,
    Point2D,
    RoomType,
    SpatialModel,
)
from mep_agent.references import is_fire as ref


def run_fire_safety(spatial: SpatialModel) -> DisciplineResult:
    equipment: list[EquipmentItem] = []
    blocks: list[PlacedBlock] = []
    linear_runs: list[LinearRun] = []

    blk_idx = 1
    eq_idx = 1
    run_idx = 1
    total_detectors = 0
    total_sprinklers = 0
    total_mcps = 0
    total_extinguishers = 0
    total_exits = 0

    for room in spatial.rooms:
        poly = room_polygon(room)

        # 1. IS 2189 Detectors (Smoke / Heat / Optical Beam)
        det_type, max_spacing_m, max_area_m2, det_ref = ref.get_detector_type(
            room.room_type, room.ceiling_height_m
        )
        if det_type is not None:
            pts = generate_grid_points_in_room(room, max_spacing_m, spatial.columns, edge_margin_m=0.8)
            min_by_area = max(1, math.ceil(room.area_m2 / max_area_m2))
            if len(pts) < min_by_area:
                pts = generate_grid_points_in_room(room, max_spacing_m * 0.75, spatial.columns, edge_margin_m=0.5)
            for pt in pts:
                blocks.append(
                    PlacedBlock(
                        id=f"DET-{blk_idx:03d}",
                        discipline=Discipline.FIRE,
                        block_name=det_type,
                        layer="F-FA-DET",
                        position=pt,
                        room_id=room.id,
                        tag=f"{det_type.split('_')[0]} ({room.id})",
                        attributes={"detector_type": det_type, "max_spacing_m": max_spacing_m},
                    )
                )
                blk_idx += 1
            total_detectors += len(pts)
            equipment.append(
                EquipmentItem(
                    tag=f"FA-{eq_idx:03d}",
                    discipline=Discipline.FIRE,
                    category="Fire Detection (IS 2189)",
                    description=f"{det_type.replace('_', ' ').title()} grid",
                    room_id=room.id,
                    room_name=room.name,
                    quantity=len(pts),
                    position_x_m=room.centroid.x,
                    position_y_m=room.centroid.y,
                    capacity=f"Max {max_area_m2:.0f} m2 / {max_spacing_m:.1f} m spacing",
                    electrical_load_kw=round(len(pts) * 0.002, 4),
                    code_reference=det_ref,
                )
            )
            eq_idx += 1

        # 2. IS 15105 Automatic Sprinklers + coordinated main/branch pipe run (F-SPRK-PIPE)
        hazard = ref.get_sprinkler_hazard(room.room_type)
        if hazard is not None:
            sp_pts = generate_grid_points_in_room(
                room, hazard.max_spacing_m, spatial.columns, edge_margin_m=0.6
            )
            min_heads = max(1, math.ceil(room.area_m2 / hazard.max_area_per_head_m2))
            if len(sp_pts) < min_heads:
                sp_pts = generate_grid_points_in_room(
                    room, hazard.max_spacing_m * 0.8, spatial.columns, edge_margin_m=0.45
                )
            for pt in sp_pts:
                blocks.append(
                    PlacedBlock(
                        id=f"SPR-{blk_idx:03d}",
                        discipline=Discipline.FIRE,
                        block_name="SPRINKLER_HEAD",
                        layer="F-SPRK-HEAD",
                        position=pt,
                        room_id=room.id,
                        tag=f"SP-{hazard.hazard_class.split('(')[-1].rstrip(')')} K{hazard.k_factor_metric:.0f}-68C",
                        attributes={
                            "hazard_class": hazard.hazard_class,
                            "k_factor": hazard.k_factor_metric,
                            "temp_rating_c": 68,
                            "density_mm_min": hazard.density_mm_min,
                        },
                    )
                )
                blk_idx += 1

            # Connect sprinkler heads with deterministic MS distribution main at mid-low band
            if len(sp_pts) >= 2:
                sp_dn = ref.size_sprinkler_pipe_dn(len(sp_pts))
                ordered = sorted(sp_pts, key=lambda p: (round(p.y, 1), p.x)) if room.width_m >= room.length_m else sorted(sp_pts, key=lambda p: (round(p.x, 1), p.y))
                ceiling_mm = room.ceiling_height_m * 1000.0
                linear_runs.append(
                    LinearRun(
                        id=f"SPPIPE-{run_idx:03d}",
                        discipline=Discipline.FIRE,
                        service="sprinkler_main",
                        layer="F-SPRK-PIPE",
                        points=ordered,
                        size_label=f"{sp_dn}Ø MS",
                        tag=f"{sp_dn}Ø SPRK ({len(sp_pts)} heads)",
                        room_id=room.id,
                        elevation_mm=round(ceiling_mm + 110.0, 1),
                        outer_width_mm=float(sp_dn + 10),
                        outer_height_mm=float(min(sp_dn + 10, 48)),
                    )
                )
                run_idx += 1

            total_sprinklers += len(sp_pts)
            equipment.append(
                EquipmentItem(
                    tag=f"SPR-{eq_idx:03d}",
                    discipline=Discipline.FIRE,
                    category="Automatic Sprinkler System (IS 15105)",
                    description=f"{hazard.hazard_class} sprinkler heads (K-{hazard.k_factor_metric:.0f}, 68°C)",
                    room_id=room.id,
                    room_name=room.name,
                    quantity=len(sp_pts),
                    position_x_m=room.centroid.x,
                    position_y_m=room.centroid.y,
                    capacity=f"{hazard.density_mm_min} mm/min over {hazard.area_of_operation_m2:.0f} m2",
                    code_reference=hazard.reference,
                )
            )
            eq_idx += 1

        # 3. Manual Call Points (MCP <= 30 m travel) near staircases, lobbies, corridors, basements, refuge
        if room.room_type in (
            RoomType.STAIRCASE,
            RoomType.LOBBY,
            RoomType.DOUBLE_HEIGHT_LOBBY,
            RoomType.CORRIDOR,
            RoomType.REFUGE_FLOOR,
            RoomType.BASEMENT,
        ):
            minx, miny, maxx, maxy = poly.bounds
            mcp_pts = generate_grid_points_in_room(
                room, ref.MCP_MAX_TRAVEL_DISTANCE_M * 0.8, spatial.columns, edge_margin_m=0.5
            )
            # Snap single MCP inside room closer to perimeter exit edge
            if len(mcp_pts) == 1 and room.width_m > 2.0:
                cand_x = min(maxx - 0.5, max(minx + 0.5, minx + 0.6))
                mcp_pts = [Point2D(x=round(cand_x, 4), y=round(room.centroid.y, 4))]
            for pt in mcp_pts:
                blocks.append(
                    PlacedBlock(
                        id=f"MCP-{blk_idx:03d}",
                        discipline=Discipline.FIRE,
                        block_name="MCP",
                        layer="F-FA-MCP",
                        position=pt,
                        room_id=room.id,
                        tag="MCP (150x200mm SIGN)",
                        attributes={"mounting_height_m": ref.MCP_MOUNTING_HEIGHT_M, "signage_mm": "150x200"},
                    )
                )
                blk_idx += 1
            total_mcps += len(mcp_pts)
            equipment.append(
                EquipmentItem(
                    tag=f"MCP-{eq_idx:03d}",
                    discipline=Discipline.FIRE,
                    category="Manual Call Point (MCP)",
                    description="Break-glass addressable MCP + photoluminescent signage 150x200mm (<= 30 m travel)",
                    room_id=room.id,
                    room_name=room.name,
                    quantity=len(mcp_pts),
                    position_x_m=mcp_pts[0].x,
                    position_y_m=mcp_pts[0].y,
                    capacity="<= 30 m travel distance",
                    code_reference="IS 2189:2008 / NBC 2016 Part 4",
                )
            )
            eq_idx += 1

        # 4. Fire Extinguishers (IS 2190)
        if room.room_type not in (RoomType.PLUMBING_SHAFT, RoomType.TERRACE, RoomType.TOILET):
            ext_count = max(1, math.ceil(room.area_m2 / ref.EXTINGUISHER_AREA_PER_UNIT_M2))
            ext_type, ext_rating = ref.get_extinguisher_spec(room.room_type)
            ext_pts = generate_grid_points_in_room(
                room, ref.EXTINGUISHER_MAX_TRAVEL_M, spatial.columns, edge_margin_m=0.5
            )[:ext_count]
            if not ext_pts:
                ext_pts = [room.centroid]
            for pt in ext_pts:
                blocks.append(
                    PlacedBlock(
                        id=f"EXT-{blk_idx:03d}",
                        discipline=Discipline.FIRE,
                        block_name="EXTINGUISHER",
                        layer="F-EXTG",
                        position=pt,
                        room_id=room.id,
                        tag=ext_type,
                        attributes={"rating": ext_rating, "signage_mm": "150x200"},
                    )
                )
                blk_idx += 1
            total_extinguishers += len(ext_pts)
            equipment.append(
                EquipmentItem(
                    tag=f"EXT-{eq_idx:03d}",
                    discipline=Discipline.FIRE,
                    category="Fire Extinguisher (IS 2190)",
                    description=f"{ext_rating} + 150x200mm signage",
                    room_id=room.id,
                    room_name=room.name,
                    quantity=len(ext_pts),
                    position_x_m=ext_pts[0].x,
                    position_y_m=ext_pts[0].y,
                    capacity=f"Max {ref.EXTINGUISHER_MAX_TRAVEL_M:.0f} m travel",
                    code_reference="IS 2190:2010 / NBC 2016 Part 4",
                )
            )
            eq_idx += 1

        # 5. Emergency Exit Signage (staircases, refuge floors, lobbies, corridors)
        if room.room_type in (
            RoomType.STAIRCASE,
            RoomType.REFUGE_FLOOR,
            RoomType.LOBBY,
            RoomType.DOUBLE_HEIGHT_LOBBY,
            RoomType.CORRIDOR,
        ):
            exit_pts = generate_grid_points_in_room(
                room, ref.EXIT_SIGN_MAX_VIEWING_DISTANCE_M, spatial.columns, edge_margin_m=0.45
            )
            for pt in exit_pts:
                blocks.append(
                    PlacedBlock(
                        id=f"EXIT-{blk_idx:03d}",
                        discipline=Discipline.FIRE,
                        block_name="EXIT_SIGN",
                        layer="F-EXIT-SIGN",
                        position=pt,
                        room_id=room.id,
                        tag="EXIT LED 150x400mm",
                        attributes={"signage_mm": "150x400", "backup_hr": 3},
                    )
                )
                blk_idx += 1
            total_exits += len(exit_pts)

    return DisciplineResult(
        discipline=Discipline.FIRE,
        equipment=equipment,
        linear_runs=linear_runs,
        blocks=blocks,
        metrics={
            "detectors": total_detectors,
            "sprinklers": total_sprinklers,
            "sprinkler_mains": len(linear_runs),
            "mcps": total_mcps,
            "extinguishers": total_extinguishers,
            "exit_signs": total_exits,
        },
    )
