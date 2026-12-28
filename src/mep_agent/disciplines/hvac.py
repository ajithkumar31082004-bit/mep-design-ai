"""Deterministic HVAC engineering engine.

Covers:
- Cooling load estimation (W, BTU/hr, TR, Supply CFM, Fresh Air/TFA CFM)
- Equal-friction rectangular duct sizing (Huebscher equation)
- Strict ceiling void compliance check (duct_h + 2*insul + hanger <= void)
- AHU zoning
- Double-height lobby strategy (occupied-zone cooling + high-level relief)
- Staircase pressurization (NBC 2016 Part 4 / BS EN 12101-6)
- Basement jet-fan ventilation (6 ACH normal / 12 ACH fire mode)
- Motorized Fire Dampers (MFDs) & TFA routing lines
"""

from __future__ import annotations

import math
from mep_agent.geometry import generate_fixed_count_points, generate_grid_points_in_room, room_polygon
from mep_agent.models import (
    Discipline,
    DisciplineResult,
    DuctSegment,
    EquipmentItem,
    LinearRun,
    PlacedBlock,
    Point2D,
    Room,
    RoomType,
    SpatialModel,
)
from mep_agent.references import ashrae_hvac as ref


def _room_cooling_load(room: Room) -> dict[str, float | int | str]:
    profile = ref.get_cooling_profile(room.room_type)
    area = room.area_m2
    occ = room.occupancy_count if room.occupancy_count is not None else max(
        1, math.ceil(area / max(profile.occupant_density_m2_per_p, 1.0))
    )
    watts_per_m2 = profile.watts_per_m2
    if room.is_double_height or room.room_type == RoomType.DOUBLE_HEIGHT_LOBBY:
        watts_per_m2 *= ref.DOUBLE_HEIGHT_PERIMETER_LOAD_MULTIPLIER

    total_w = area * watts_per_m2
    total_tr = total_w / ref.WATTS_PER_TR
    sensible_btu = total_w * profile.sensible_heat_ratio * ref.W_TO_BTU_HR
    supply_cfm = sensible_btu / (1.08 * profile.supply_delta_t_f)
    oa_cfm = occ * profile.oa_cfm_per_person + area * profile.oa_cfm_per_m2

    return {
        "occupancy": occ,
        "total_w": round(total_w, 1),
        "total_tr": round(total_tr, 2),
        "supply_cfm": round(supply_cfm, 0),
        "tfa_cfm": round(oa_cfm, 0),
        "reference": profile.reference,
    }


def _nearest_origin(room: Room, candidates: list[Room]) -> Point2D:
    if not candidates:
        poly = room_polygon(room)
        minx, miny, _, maxy = poly.bounds
        return Point2D(x=round(minx + 0.5, 4), y=round((miny + maxy) / 2.0, 4))
    best = min(
        candidates,
        key=lambda c: math.hypot(c.centroid.x - room.centroid.x, c.centroid.y - room.centroid.y),
    )
    return best.centroid


def run_hvac(spatial: SpatialModel, max_duct_depth_mm: int | None = None) -> DisciplineResult:
    equipment: list[EquipmentItem] = []
    ducts: list[DuctSegment] = []
    blocks: list[PlacedBlock] = []
    linear_runs: list[LinearRun] = []

    ahu_rooms = spatial.rooms_of_type(RoomType.AHU_ROOM)
    total_tr = 0.0
    total_supply_cfm = 0.0
    total_tfa_cfm = 0.0
    zone_loads: dict[str, dict[str, float]] = {}

    duct_idx = 1
    blk_idx = 1
    eq_idx = 1

    # Place AHUs in designated AHU rooms (or virtual zone anchor)
    if ahu_rooms:
        for idx, ahu_rm in enumerate(ahu_rooms, start=1):
            blocks.append(
                PlacedBlock(
                    id=f"HVAC-AHU-{idx:02d}",
                    discipline=Discipline.HVAC,
                    block_name="AHU_UNIT",
                    layer="M-HVAC-EQUP",
                    position=ahu_rm.centroid,
                    room_id=ahu_rm.id,
                    tag=f"AHU-{idx:02d}",
                )
            )

    for room in spatial.rooms:
        profile = ref.get_cooling_profile(room.room_type)
        void_mm = room.effective_void_mm

        # 1. Conditioned spaces: cooling load, diffusers, grilles, ducts, TFA, MFD
        if profile.conditioned:
            load = _room_cooling_load(room)
            tr = float(load["total_tr"])
            supply_cfm = float(load["supply_cfm"])
            tfa_cfm = float(load["tfa_cfm"])
            total_tr += tr
            total_supply_cfm += supply_cfm
            total_tfa_cfm += tfa_cfm

            ahu_id = "AHU-01"
            if ahu_rooms:
                nearest_ahu_idx = min(
                    range(len(ahu_rooms)),
                    key=lambda i: math.hypot(
                        ahu_rooms[i].centroid.x - room.centroid.x,
                        ahu_rooms[i].centroid.y - room.centroid.y,
                    ),
                )
                ahu_id = f"AHU-{nearest_ahu_idx + 1:02d}"
            zone_loads.setdefault(ahu_id, {"tr": 0.0, "cfm": 0.0, "tfa_cfm": 0.0})
            zone_loads[ahu_id]["tr"] += tr
            zone_loads[ahu_id]["cfm"] += supply_cfm
            zone_loads[ahu_id]["tfa_cfm"] += tfa_cfm

            # Supply diffusers inside room bounds, clear of columns
            num_diffusers = max(1, math.ceil(supply_cfm / 600.0))
            diff_cfm = supply_cfm / num_diffusers
            diff_size, _, diff_throw = ref.select_diffuser(diff_cfm)
            diff_pts = generate_fixed_count_points(room, num_diffusers, spatial.columns)
            for pt in diff_pts:
                blocks.append(
                    PlacedBlock(
                        id=f"SD-{blk_idx:03d}",
                        discipline=Discipline.HVAC,
                        block_name="SUPPLY_DIFFUSER",
                        layer="M-HVAC-SUPD",
                        position=pt,
                        room_id=room.id,
                        tag=f"SD {diff_size} / {int(round(diff_cfm))} CFM",
                        attributes={"cfm": round(diff_cfm, 1), "size_mm": diff_size, "throw_m": diff_throw},
                    )
                )
                blk_idx += 1

            # Return air grilles (high-level relief for double-height lobby)
            num_grilles = max(1, math.ceil(num_diffusers / 2))
            ret_cfm = supply_cfm * 0.90  # 10% positive pressure margin
            ret_pts = generate_fixed_count_points(room, num_grilles, spatial.columns)
            for pt in ret_pts:
                # Offset slightly from supply diffuser so symbols remain distinct
                gx = pt.x + 0.55 if room.width_m > 3.0 else pt.x
                gy = pt.y + 0.35 if room.length_m > 3.0 else pt.y
                pos = Point2D(x=round(gx, 4), y=round(gy, 4))
                if not room_polygon(room).contains(__import__("shapely.geometry", fromlist=["Point"]).Point(pos.x, pos.y)):
                    pos = pt
                is_dh = room.is_double_height or room.room_type == RoomType.DOUBLE_HEIGHT_LOBBY
                blocks.append(
                    PlacedBlock(
                        id=f"RG-{blk_idx:03d}",
                        discipline=Discipline.HVAC,
                        block_name="RETURN_GRILLE",
                        layer="M-HVAC-RETD",
                        position=pos,
                        room_id=room.id,
                        tag=f"{'HIGH-' if is_dh else ''}RG / {int(round(ret_cfm / num_grilles))} CFM",
                        attributes={"cfm": round(ret_cfm / num_grilles, 1), "strategy": "high_level_relief" if is_dh else "ceiling_return"},
                    )
                )
                blk_idx += 1

            # Main supply duct segment across room spine
            poly = room_polygon(room)
            minx, miny, maxx, maxy = poly.bounds
            if room.width_m >= room.length_m:
                d_start = Point2D(x=round(minx + 0.6, 4), y=room.centroid.y)
                d_end = Point2D(x=round(maxx - 0.6, 4), y=room.centroid.y)
                r_start = Point2D(x=round(minx + 0.6, 4), y=round(room.centroid.y - 0.75, 4))
                r_end = Point2D(x=round(maxx - 0.6, 4), y=round(room.centroid.y - 0.75, 4))
            else:
                d_start = Point2D(x=room.centroid.x, y=round(miny + 0.6, 4))
                d_end = Point2D(x=room.centroid.x, y=round(maxy - 0.6, 4))
                r_start = Point2D(x=round(room.centroid.x - 0.75, 4), y=round(miny + 0.6, 4))
                r_end = Point2D(x=round(room.centroid.x - 0.75, 4), y=round(maxy - 0.6, 4))

            ceiling_mm = room.ceiling_height_m * 1000.0
            # Supply duct sizing (with ceiling void compliance & optional Olympia 400 mm cap)
            s_sized = ref.size_rectangular_duct(
                airflow_cfm=supply_cfm,
                service="supply",
                available_void_mm=void_mm,
                is_main=(supply_cfm >= 1500.0),
                max_duct_depth_mm=max_duct_depth_mm,
            )
            s_outer_h = int(s_sized["height_mm"]) + 2 * int(s_sized["insulation_mm"])
            s_elev = round(ceiling_mm + void_mm - int(s_sized["hanger_clearance_mm"]) - s_outer_h / 2.0, 1)
            ducts.append(
                DuctSegment(
                    id=f"SDUCT-{duct_idx:03d}",
                    service="supply",
                    room_id=room.id,
                    start=d_start,
                    end=d_end,
                    airflow_cfm=round(supply_cfm, 1),
                    width_mm=int(s_sized["width_mm"]),
                    height_mm=int(s_sized["height_mm"]),
                    insulation_mm=int(s_sized["insulation_mm"]),
                    hanger_clearance_mm=int(s_sized["hanger_clearance_mm"]),
                    velocity_ms=float(s_sized["velocity_ms"]),
                    friction_pa_m=float(s_sized["friction_pa_m"]),
                    available_void_mm=void_mm,
                    void_compliant=bool(s_sized["void_compliant"]),
                    aspect_ratio=float(s_sized["aspect_ratio"]),
                    tag=str(s_sized["tag"]),
                    reference=str(load["reference"]),
                    layer="M-HVAC-SUPD",
                    elevation_mm=s_elev,
                )
            )
            duct_idx += 1

            # Return duct sizing
            r_sized = ref.size_rectangular_duct(
                airflow_cfm=ret_cfm,
                service="return",
                available_void_mm=void_mm,
                is_main=(ret_cfm >= 1500.0),
                max_duct_depth_mm=max_duct_depth_mm,
            )
            r_outer_h = int(r_sized["height_mm"]) + 2 * int(r_sized["insulation_mm"])
            r_elev = round(ceiling_mm + void_mm - int(r_sized["hanger_clearance_mm"]) - r_outer_h / 2.0, 1)
            ducts.append(
                DuctSegment(
                    id=f"RDUCT-{duct_idx:03d}",
                    service="return",
                    room_id=room.id,
                    start=r_start,
                    end=r_end,
                    airflow_cfm=round(ret_cfm, 1),
                    width_mm=int(r_sized["width_mm"]),
                    height_mm=int(r_sized["height_mm"]),
                    insulation_mm=int(r_sized["insulation_mm"]),
                    hanger_clearance_mm=int(r_sized["hanger_clearance_mm"]),
                    velocity_ms=float(r_sized["velocity_ms"]),
                    friction_pa_m=float(r_sized["friction_pa_m"]),
                    available_void_mm=void_mm,
                    void_compliant=bool(r_sized["void_compliant"]),
                    aspect_ratio=float(r_sized["aspect_ratio"]),
                    tag=f"RA {r_sized['tag']}",
                    reference=str(load["reference"]),
                    layer="M-HVAC-RETD",
                    elevation_mm=r_elev,
                )
            )
            duct_idx += 1

            # TFA (Treated Fresh Air) line & sizing
            if tfa_cfm > 0:
                t_sized = ref.size_rectangular_duct(
                    airflow_cfm=tfa_cfm,
                    service="tfa",
                    available_void_mm=void_mm,
                    is_main=False,
                    max_duct_depth_mm=max_duct_depth_mm,
                )
                t_outer_h = int(t_sized["height_mm"]) + 2 * int(t_sized["insulation_mm"])
                t_elev = round(ceiling_mm + void_mm - int(t_sized["hanger_clearance_mm"]) - t_outer_h / 2.0, 1)
                origin = _nearest_origin(room, ahu_rooms)
                linear_runs.append(
                    LinearRun(
                        id=f"TFA-{duct_idx:03d}",
                        discipline=Discipline.HVAC,
                        service="tfa",
                        layer="M-HVAC-TFA",
                        points=[origin, d_start],
                        size_label=f"{t_sized['width_mm']}x{t_sized['height_mm']}",
                        tag=f"TFA {t_sized['tag']}",
                        room_id=room.id,
                        elevation_mm=t_elev,
                        outer_width_mm=float(t_sized["width_mm"]) + 2 * int(t_sized["insulation_mm"]),
                        outer_height_mm=float(t_outer_h),
                    )
                )

            # Motorized Fire Damper (MFD) at room entry point
            blocks.append(
                PlacedBlock(
                    id=f"MFD-{blk_idx:03d}",
                    discipline=Discipline.HVAC,
                    block_name="MOTORIZED_FIRE_DAMPER",
                    layer="M-HVAC-MFD",
                    position=d_start,
                    room_id=room.id,
                    tag=f"MFD {s_sized['width_mm']}x{s_sized['height_mm']}",
                    attributes={"fire_rating_hr": 2, "actuator": "24V spring-return"},
                )
            )
            blk_idx += 1

            # Schedule entry for zone
            note = "Double-height lobby: stratified occupied zone cooling (3.0m) + high-level return/relief." if (
                room.is_double_height or room.room_type == RoomType.DOUBLE_HEIGHT_LOBBY
            ) else f"Served by {ahu_id}; ceiling void {void_mm:.0f} mm ({'OK' if s_sized['void_compliant'] else 'CLASH'})"
            equipment.append(
                EquipmentItem(
                    tag=f"HVAC-Z-{eq_idx:03d}",
                    discipline=Discipline.HVAC,
                    category="Zone Cooling & Air Distribution",
                    description=f"{room.name} ({room.room_type.value}) - {num_diffusers}x SD {diff_size}, {num_grilles}x RG, 1x MFD",
                    room_id=room.id,
                    room_name=room.name,
                    quantity=num_diffusers,
                    position_x_m=room.centroid.x,
                    position_y_m=room.centroid.y,
                    capacity=f"{tr:.2f} TR / {int(round(supply_cfm))} CFM / TFA {int(round(tfa_cfm))} CFM",
                    electrical_load_kw=round(tr * 0.95, 2),
                    dimensions_mm=f"{s_sized['width_mm']}x{s_sized['height_mm']}",
                    code_reference=str(load["reference"]),
                    notes=note,
                )
            )
            eq_idx += 1

        # 2. Basement jet-fan ventilation (6 ACH normal / 12 ACH fire mode)
        elif room.room_type == RoomType.BASEMENT:
            vol_m3 = room.area_m2 * room.ceiling_height_m
            normal_cmh = vol_m3 * 6.0
            fire_cmh = vol_m3 * 12.0
            normal_cfm = normal_cmh / 1.699
            fire_cfm = fire_cmh / 1.699
            jet_count = max(2, math.ceil(room.area_m2 / ref.JET_FAN_AREA_COVERAGE_M2))
            jf_pts = generate_grid_points_in_room(room, ref.JET_FAN_SPACING_M, spatial.columns)
            if len(jf_pts) < jet_count:
                jf_pts = generate_fixed_count_points(room, jet_count, spatial.columns)

            for i, pt in enumerate(jf_pts, start=1):
                blocks.append(
                    PlacedBlock(
                        id=f"JF-{blk_idx:03d}",
                        discipline=Discipline.HVAC,
                        block_name="JET_FAN",
                        layer="M-HVAC-JETF",
                        position=pt,
                        room_id=room.id,
                        tag=f"JF-{i:02d} (50N / 6-12 ACH)",
                        attributes={"thrust_n": ref.JET_FAN_UNIT_THRUST_N, "airflow_cmh": ref.JET_FAN_AIRFLOW_CMH},
                    )
                )
                blk_idx += 1

            equipment.append(
                EquipmentItem(
                    tag=f"JF-GRP-{eq_idx:03d}",
                    discipline=Discipline.HVAC,
                    category="Basement Jet Fan Ventilation",
                    description=f"Induction Jet Fans ({len(jf_pts)} nos) - 6 ACH normal / 12 ACH fire mode",
                    room_id=room.id,
                    room_name=room.name,
                    quantity=len(jf_pts),
                    position_x_m=room.centroid.x,
                    position_y_m=room.centroid.y,
                    capacity=f"Normal {int(round(normal_cfm))} CFM / Fire {int(round(fire_cfm))} CFM",
                    electrical_load_kw=round(len(jf_pts) * ref.JET_FAN_POWER_KW, 2),
                    dimensions_mm="50N thrust",
                    code_reference="NBC 2016 Part 4 Cl. 4.6.2 (6 ACH Normal / 12 ACH Fire)",
                    notes=f"Basement volume {vol_m3:.0f} m3; {normal_cmh:.0f} CMH normal / {fire_cmh:.0f} CMH fire",
                )
            )
            eq_idx += 1

        # 3. Staircase pressurization (50 Pa differential, >= 0.75 m/s open-door velocity)
        elif room.room_type == RoomType.STAIRCASE:
            door_flow_m3s = ref.STAIRCASE_OPEN_DOOR_AREA_M2 * ref.STAIRCASE_MIN_DOOR_VELOCITY_MS
            design_m3s = door_flow_m3s * ref.STAIRCASE_LEAKAGE_SAFETY_FACTOR
            press_cfm = design_m3s * ref.M3S_TO_CFM
            p_sized = ref.size_rectangular_duct(
                airflow_cfm=press_cfm,
                service="pressurization",
                available_void_mm=max(void_mm, 650.0),
                is_main=True,
            )
            blocks.append(
                PlacedBlock(
                    id=f"SPF-{blk_idx:03d}",
                    discipline=Discipline.HVAC,
                    block_name="PRESSURIZATION_FAN",
                    layer="M-HVAC-PRES",
                    position=room.centroid,
                    room_id=room.id,
                    tag=f"SPF / {int(round(press_cfm))} CFM @ 50Pa",
                    attributes={"delta_pa": ref.STAIRCASE_PRESSURIZATION_DELTA_PA, "door_vel_ms": ref.STAIRCASE_MIN_DOOR_VELOCITY_MS},
                )
            )
            blk_idx += 1
            equipment.append(
                EquipmentItem(
                    tag=f"SPF-{eq_idx:03d}",
                    discipline=Discipline.HVAC,
                    category="Staircase Pressurization",
                    description="Pressurization Fan & Relief Damper (50 Pa differential)",
                    room_id=room.id,
                    room_name=room.name,
                    quantity=1,
                    position_x_m=room.centroid.x,
                    position_y_m=room.centroid.y,
                    capacity=f"{int(round(press_cfm))} CFM @ 50 Pa",
                    electrical_load_kw=2.2,
                    dimensions_mm=f"{p_sized['width_mm']}x{p_sized['height_mm']}",
                    code_reference="NBC 2016 Part 4 / BS EN 12101-6",
                    notes="Maintains >= 0.75 m/s velocity across open 1.0x2.0 m fire door",
                )
            )
            eq_idx += 1

    # Add consolidated AHU schedule rows
    for ahu_id, zdata in sorted(zone_loads.items()):
        ahu_pos = ahu_rooms[0].centroid if ahu_rooms else Point2D(x=0.0, y=0.0)
        equipment.append(
            EquipmentItem(
                tag=ahu_id,
                discipline=Discipline.HVAC,
                category="Air Handling Unit (AHU)",
                description=f"Double-skin AHU serving zone {ahu_id}",
                room_id=ahu_rooms[0].id if ahu_rooms else "ZONE",
                room_name=ahu_rooms[0].name if ahu_rooms else "Mechanical Zone",
                quantity=1,
                position_x_m=ahu_pos.x,
                position_y_m=ahu_pos.y,
                capacity=f"{zdata['tr']:.2f} TR / {int(round(zdata['cfm']))} CFM (TFA {int(round(zdata['tfa_cfm']))} CFM)",
                electrical_load_kw=round(zdata["tr"] * 0.85, 2),
                dimensions_mm="Modular",
                code_reference="ASHRAE 62.1-2022 / NBC 2016 Part 8",
                notes="Includes VFD supply/return fans, chilled-water coil, and MERV-13 filter bank",
            )
        )

    return DisciplineResult(
        discipline=Discipline.HVAC,
        equipment=equipment,
        ducts=ducts,
        linear_runs=linear_runs,
        blocks=blocks,
        metrics={
            "total_cooling_tr": round(total_tr, 2),
            "total_supply_cfm": round(total_supply_cfm, 0),
            "total_tfa_cfm": round(total_tfa_cfm, 0),
            "ahu_count": max(1, len(zone_loads)),
            "duct_segments": len(ducts),
        },
    )
