"""Deterministic Plumbing & Mandatory Local Exhaust engineering engine.

Covers:
- IS 1172 / IS 2065 water supply demand & pipe sizing
- IS 1742 drainage pipe sizing & slope
- Shaft/riser placement & routing
- Mandatory local exhaust fans & ducts for STP, EV charging, pump room, toilet, DG room
"""

from __future__ import annotations

import math
from mep_agent.models import (
    Discipline,
    DisciplineResult,
    DuctSegment,
    EquipmentItem,
    LinearRun,
    PlacedBlock,
    RoomType,
    SpatialModel,
)
from mep_agent.references import ashrae_hvac as hvac_ref
from mep_agent.references import is_plumbing as ref


def run_plumbing(spatial: SpatialModel) -> DisciplineResult:
    equipment: list[EquipmentItem] = []
    blocks: list[PlacedBlock] = []
    linear_runs: list[LinearRun] = []
    ducts: list[DuctSegment] = []

    shafts = spatial.plumbing_shafts
    riser_origin = shafts[0].centroid if shafts else None

    blk_idx = 1
    eq_idx = 1
    duct_idx = 1
    total_water_lps = 0.0
    total_wsfu = 0.0
    total_dfu = 0
    total_exhaust_cfm = 0.0

    # Place plumbing risers in each shaft (tagged PL-SH)
    for idx, shaft in enumerate(shafts, start=1):
        blocks.append(
            PlacedBlock(
                id=f"PR-{idx:02d}",
                discipline=Discipline.PLUMBING,
                block_name="PLUMBING_RISER",
                layer="P-RISER",
                position=shaft.centroid,
                room_id=shaft.id,
                tag=f"PL-SH-{idx:02d} (CW/HW/FLSH/SW/RW)",
            )
        )

    # Size water supply (CW/HW/Flushing), soil/waste drainage, rainwater & fixture units
    for room in spatial.rooms:
        ceiling_mm = room.ceiling_height_m * 1000.0
        # Coordinated PHE service band: [CH+145, CH+195] (above sprinkler CH+85..135, below HVAC)
        pipe_elev_mm = round(ceiling_mm + 170.0, 1)

        if room.room_type in (RoomType.TOILET, RoomType.PANTRY, RoomType.STP, RoomType.PUMP_ROOM):
            wsfu_c = 0.0
            wsfu_h = 0.0
            wsfu_f = 0.0
            dfu = 0
            room_fixtures: list[tuple[str, int]] = []

            if room.room_type == RoomType.TOILET:
                wc_count = max(1, math.ceil(room.area_m2 / 5.0))
                whb_count = max(1, wc_count)
                room_fixtures = [("WC", wc_count), ("WHB", whb_count), ("FT", max(1, math.ceil(wc_count / 2)))]
            elif room.room_type == RoomType.PANTRY:
                room_fixtures = [("SINK", 1), ("FT", 1)]
            elif room.room_type == RoomType.STP:
                room_fixtures = [("HOSE", 2), ("FT", 2)]
                dfu += 32  # Process backwash/effluent load
            else:  # PUMP_ROOM
                room_fixtures = [("HOSE", 2), ("FT", 2)]
                dfu += 12

            # Accumulate WSFU & DFU and place real fixture blocks inside room
            from mep_agent.geometry import generate_fixed_count_points
            total_blk_count = sum(q for _, q in room_fixtures)
            fx_pts = generate_fixed_count_points(room, max(1, total_blk_count), spatial.columns)
            pt_cursor = 0
            for fcode, qty in room_fixtures:
                fspec = ref.FIXTURE_UNITS[fcode]
                wsfu_c += fspec.wsfu_cold * qty
                wsfu_h += fspec.wsfu_hot * qty
                wsfu_f += fspec.wsfu_flushing * qty
                dfu += fspec.dfu * qty
                for _ in range(qty):
                    pt = fx_pts[pt_cursor % len(fx_pts)]
                    pt_cursor += 1
                    blocks.append(
                        PlacedBlock(
                            id=f"{fcode}-{blk_idx:03d}",
                            discipline=Discipline.PLUMBING,
                            block_name=fspec.block_name,
                            layer="P-SANR-FIXT",
                            position=pt,
                            room_id=room.id,
                            tag=fcode,
                            attributes={"wsfu_cold": fspec.wsfu_cold, "wsfu_hot": fspec.wsfu_hot, "wsfu_flushing": fspec.wsfu_flushing, "dfu": fspec.dfu},
                        )
                    )
                    blk_idx += 1

            room_wsfu = round(wsfu_c + wsfu_h + wsfu_f, 2)
            total_wsfu += room_wsfu
            total_dfu += dfu

            cw_lps = ref.wsfu_to_lps(wsfu_c) if wsfu_c > 0 else (1.8 if room.room_type == RoomType.STP else (2.5 if room.room_type == RoomType.PUMP_ROOM else 0.0))
            if room.room_type in (RoomType.STP, RoomType.PUMP_ROOM):
                cw_lps = max(cw_lps, 1.8 if room.room_type == RoomType.STP else 2.5)
            hw_lps = ref.wsfu_to_lps(wsfu_h) if wsfu_h > 0 else 0.0
            flsh_lps = ref.wsfu_to_lps(wsfu_f) if wsfu_f > 0 else 0.0
            flow_lps = round(cw_lps + hw_lps + flsh_lps, 2)
            total_water_lps += flow_lps

            ws_dn, ws_vel = ref.size_water_pipe_dn(max(cw_lps, 0.1))
            dr_dn, dr_slope = ref.size_drainage_pipe_dn(dfu)

            if riser_origin is not None:
                # Domestic Cold Water (CWS / DWS)
                if cw_lps > 0:
                    linear_runs.append(
                        LinearRun(
                            id=f"CW-{eq_idx:03d}",
                            discipline=Discipline.PLUMBING,
                            service="water_cold",
                            layer="P-DOMW-PIPE",
                            points=[riser_origin, room.centroid],
                            size_label=f"{ws_dn}Ø CWS",
                            tag=f"{ws_dn}Ø CWS / DWS ({ws_vel} m/s)",
                            room_id=room.id,
                            elevation_mm=pipe_elev_mm,
                            outer_width_mm=float(ws_dn + 8),
                            outer_height_mm=float(min(ws_dn + 8, 48)),
                        )
                    )
                # Domestic Hot Water (HWS)
                if hw_lps > 0:
                    hw_dn, hw_vel = ref.size_water_pipe_dn(hw_lps)
                    linear_runs.append(
                        LinearRun(
                            id=f"HW-{eq_idx:03d}",
                            discipline=Discipline.PLUMBING,
                            service="water_hot",
                            layer="P-DOMW-HW",
                            points=[riser_origin, room.centroid],
                            size_label=f"{hw_dn}Ø HWS",
                            tag=f"{hw_dn}Ø HWS ({hw_vel} m/s)",
                            room_id=room.id,
                            elevation_mm=pipe_elev_mm,
                            outer_width_mm=float(hw_dn + 14),
                            outer_height_mm=float(min(hw_dn + 14, 48)),
                        )
                    )
                # Treated Flushing Water (FWS)
                if flsh_lps > 0:
                    fl_dn, fl_vel = ref.size_water_pipe_dn(flsh_lps)
                    linear_runs.append(
                        LinearRun(
                            id=f"FLSH-{eq_idx:03d}",
                            discipline=Discipline.PLUMBING,
                            service="water_flushing",
                            layer="P-FLSH-PIPE",
                            points=[riser_origin, room.centroid],
                            size_label=f"{fl_dn}Ø FWS",
                            tag=f"{fl_dn}Ø FWS DROP 1200mm AFFL",
                            room_id=room.id,
                            elevation_mm=pipe_elev_mm,
                            outer_width_mm=float(fl_dn + 8),
                            outer_height_mm=float(min(fl_dn + 8, 48)),
                        )
                    )
                # Soil / Waste Drainage (SP / WP) with slope
                dr_code = "SP" if room.room_type == RoomType.TOILET else "WP"
                linear_runs.append(
                    LinearRun(
                        id=f"DR-{eq_idx:03d}",
                        discipline=Discipline.PLUMBING,
                        service="drainage",
                        layer="P-SANR-PIPE",
                        points=[room.centroid, riser_origin],
                        size_label=f"{dr_dn}Ø {dr_code} @ {dr_slope}",
                        tag=f"{dr_dn}Ø {dr_code} ({dr_slope})",
                        room_id=room.id,
                        elevation_mm=pipe_elev_mm,
                        outer_width_mm=float(dr_dn + 10),
                        outer_height_mm=float(min(dr_dn + 10, 50)),
                    )
                )

            equipment.append(
                EquipmentItem(
                    tag=f"PLM-{eq_idx:03d}",
                    discipline=Discipline.PLUMBING,
                    category="Water Supply & Drainage (PHE)",
                    description=f"{ws_dn}Ø CWS / {dr_dn}Ø {'SP' if room.room_type == RoomType.TOILET else 'WP'} ({dr_slope}) | {room_wsfu:.1f} WSFU / {dfu} DFU",
                    room_id=room.id,
                    room_name=room.name,
                    quantity=total_blk_count,
                    position_x_m=room.centroid.x,
                    position_y_m=room.centroid.y,
                    capacity=f"{flow_lps:.2f} L/s | {room_wsfu:.1f} WSFU / {dfu} DFU",
                    dimensions_mm=f"{ws_dn}Ø/{dr_dn}Ø",
                    code_reference="IS 1172:1993 / IS 2065:1983 / IS 1742:1983",
                    notes=f"CWS={cw_lps:.2f} L/s (450mm drop), HWS={hw_lps:.2f} L/s, FWS={flsh_lps:.2f} L/s (1050/1200mm drop)",
                )
            )
            eq_idx += 1

        # Terrace rainwater drainage (P-RAIN-PIPE)
        elif room.room_type == RoomType.TERRACE:
            rw_dn, rw_slope = ref.size_rainwater_pipe_dn(room.area_m2)
            if riser_origin is not None:
                linear_runs.append(
                    LinearRun(
                        id=f"RW-{eq_idx:03d}",
                        discipline=Discipline.PLUMBING,
                        service="rainwater",
                        layer="P-RAIN-PIPE",
                        points=[room.centroid, riser_origin],
                        size_label=f"{rw_dn}Ø RWP @ {rw_slope}",
                        tag=f"{rw_dn}Ø RWP ({rw_slope})",
                        room_id=room.id,
                        elevation_mm=pipe_elev_mm,
                        outer_width_mm=float(rw_dn + 10),
                        outer_height_mm=float(min(rw_dn + 10, 50)),
                    )
                )
            equipment.append(
                EquipmentItem(
                    tag=f"RWP-{eq_idx:03d}",
                    discipline=Discipline.PLUMBING,
                    category="Rainwater Drainage (IS 1742)",
                    description=f"Terrace rainwater down-take pipe DN{rw_dn} @ {rw_slope}",
                    room_id=room.id,
                    room_name=room.name,
                    quantity=1,
                    position_x_m=room.centroid.x,
                    position_y_m=room.centroid.y,
                    capacity=f"{room.area_m2:.1f} m2 catchment @ 100 mm/hr",
                    dimensions_mm=f"DN{rw_dn}",
                    code_reference="IS 1742:1983 / NBC 2016 Part 9",
                )
            )
            eq_idx += 1

        # Mandatory local exhaust extraction (TEF / STP / EV / pump room / toilet / DG)
        req = ref.MANDATORY_LOCAL_EXHAUSTS.get(room.room_type)
        if req is not None:
            vol_m3 = room.area_m2 * room.ceiling_height_m
            ex_cmh = vol_m3 * req.required_ach
            ex_cfm = ex_cmh / 1.699
            total_exhaust_cfm += ex_cfm
            ex_sized = hvac_ref.size_rectangular_duct(
                airflow_cfm=ex_cfm,
                service="exhaust",
                available_void_mm=max(room.effective_void_mm, 500.0),
                is_main=False,
            )
            # Route exhaust duct in upper-mid band clear of TFA/supply spine by offsetting Y when co-linear with shaft
            from mep_agent.models import Point2D
            ex_start = room.centroid
            ex_end = riser_origin if riser_origin is not None else room.centroid
            if riser_origin is not None and abs(ex_start.y - ex_end.y) < 0.8 and abs(ex_start.x - ex_end.x) > 4.0:
                offset_y = round(ex_start.y + 0.95, 4)
                ex_start = Point2D(x=ex_start.x, y=offset_y)
                ex_end = Point2D(x=ex_end.x, y=offset_y)
            ex_elev = round(ceiling_mm + max(room.effective_void_mm, 500.0) - hvac_ref.HANGER_CLEARANCE_MM - int(ex_sized["height_mm"]) / 2.0, 1)

            blocks.append(
                PlacedBlock(
                    id=f"EXF-{blk_idx:03d}",
                    discipline=Discipline.PLUMBING,
                    block_name="EXHAUST_FAN",
                    layer="M-EXH-FAN",
                    position=room.centroid,
                    room_id=room.id,
                    tag=f"{'TEF' if room.room_type == RoomType.TOILET else 'EXF'} {int(round(ex_cfm))} CFM ({req.required_ach:.0f} ACH)",
                    attributes={"room_type": room.room_type.value, "ach": req.required_ach, "cfm": round(ex_cfm, 1)},
                )
            )
            blk_idx += 1

            ducts.append(
                DuctSegment(
                    id=f"EDUCT-{duct_idx:03d}",
                    service="exhaust",
                    room_id=room.id,
                    start=ex_start,
                    end=ex_end,
                    airflow_cfm=round(ex_cfm, 1),
                    width_mm=int(ex_sized["width_mm"]),
                    height_mm=int(ex_sized["height_mm"]),
                    insulation_mm=0,
                    hanger_clearance_mm=hvac_ref.HANGER_CLEARANCE_MM,
                    velocity_ms=float(ex_sized["velocity_ms"]),
                    friction_pa_m=float(ex_sized["friction_pa_m"]),
                    available_void_mm=room.effective_void_mm,
                    void_compliant=bool(ex_sized["void_compliant"]),
                    aspect_ratio=float(ex_sized["aspect_ratio"]),
                    tag=f"EX {ex_sized['tag']}",
                    reference=req.reference,
                    layer="M-EXH-DUCT",
                    elevation_mm=ex_elev,
                )
            )
            duct_idx += 1

            equipment.append(
                EquipmentItem(
                    tag=f"EXF-{eq_idx:03d}",
                    discipline=Discipline.PLUMBING,
                    category="Mandatory Local Exhaust",
                    description=f"{req.service_label} ({req.required_ach:.0f} ACH)",
                    room_id=room.id,
                    room_name=room.name,
                    quantity=1,
                    position_x_m=room.centroid.x,
                    position_y_m=room.centroid.y,
                    capacity=f"{int(round(ex_cfm))} CFM ({ex_cmh:.0f} CMH)",
                    electrical_load_kw=round(max(0.18, ex_cfm / 4500.0), 2),
                    dimensions_mm=f"{ex_sized['width_mm']}x{ex_sized['height_mm']}",
                    code_reference=req.reference,
                )
            )
            eq_idx += 1

    return DisciplineResult(
        discipline=Discipline.PLUMBING,
        equipment=equipment,
        ducts=ducts,
        linear_runs=linear_runs,
        blocks=blocks,
        metrics={
            "total_water_lps": round(total_water_lps, 2),
            "total_wsfu": round(total_wsfu, 2),
            "total_dfu": total_dfu,
            "total_exhaust_cfm": round(total_exhaust_cfm, 0),
            "plumbing_shafts": len(shafts),
        },
    )
