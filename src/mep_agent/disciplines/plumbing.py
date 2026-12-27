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
    total_exhaust_cfm = 0.0

    # Place plumbing risers in each shaft
    for idx, shaft in enumerate(shafts, start=1):
        blocks.append(
            PlacedBlock(
                id=f"PR-{idx:02d}",
                discipline=Discipline.PLUMBING,
                block_name="PLUMBING_RISER",
                layer="P-RISER",
                position=shaft.centroid,
                room_id=shaft.id,
                tag=f"WS/SW/RW RISER-{idx:02d}",
            )
        )

    # Size water supply & drainage branches for wet rooms
    for room in spatial.rooms:
        if room.room_type in (RoomType.TOILET, RoomType.PANTRY, RoomType.STP, RoomType.PUMP_ROOM):
            # Deterministic fixture/flow estimation from area & room type
            if room.room_type == RoomType.TOILET:
                occ = max(2, math.ceil(room.area_m2 / 2.5))
                flow_lps = round((occ * ref.OFFICE_LPCD / 86400.0) * ref.PEAK_FACTOR * 8.0, 2)
                dfu = max(8, occ * 4)
            elif room.room_type == RoomType.PANTRY:
                flow_lps = 0.45
                dfu = 6
            elif room.room_type == RoomType.STP:
                flow_lps = 1.8
                dfu = 40
            else:  # PUMP_ROOM
                flow_lps = 2.5
                dfu = 20

            total_water_lps += flow_lps
            ws_dn, ws_vel = ref.size_water_pipe_dn(flow_lps)
            dr_dn, dr_slope = ref.size_drainage_pipe_dn(dfu)

            blocks.append(
                PlacedBlock(
                    id=f"FT-{blk_idx:03d}",
                    discipline=Discipline.PLUMBING,
                    block_name="FLOOR_TRAP",
                    layer="P-SANR-FIXT",
                    position=room.centroid,
                    room_id=room.id,
                    tag=f"DN{ws_dn} WS / DN{dr_dn} DR",
                    attributes={"ws_dn": ws_dn, "ws_vel_ms": ws_vel, "dr_dn": dr_dn, "dr_slope": dr_slope},
                )
            )
            blk_idx += 1

            if riser_origin is not None:
                linear_runs.append(
                    LinearRun(
                        id=f"WS-{eq_idx:03d}",
                        discipline=Discipline.PLUMBING,
                        service="water_supply",
                        layer="P-DOMW-PIPE",
                        points=[riser_origin, room.centroid],
                        size_label=f"DN{ws_dn} CPVC",
                        tag=f"WS DN{ws_dn} ({ws_vel} m/s)",
                        room_id=room.id,
                    )
                )
                linear_runs.append(
                    LinearRun(
                        id=f"DR-{eq_idx:03d}",
                        discipline=Discipline.PLUMBING,
                        service="drainage",
                        layer="P-SANR-PIPE",
                        points=[room.centroid, riser_origin],
                        size_label=f"DN{dr_dn} @ {dr_slope}",
                        tag=f"DR DN{dr_dn} ({dr_slope})",
                        room_id=room.id,
                    )
                )

            equipment.append(
                EquipmentItem(
                    tag=f"PLM-{eq_idx:03d}",
                    discipline=Discipline.PLUMBING,
                    category="Water Supply & Drainage",
                    description=f"WS DN{ws_dn} ({ws_vel} m/s) / Drainage DN{dr_dn} ({dr_slope})",
                    room_id=room.id,
                    room_name=room.name,
                    quantity=1,
                    position_x_m=room.centroid.x,
                    position_y_m=room.centroid.y,
                    capacity=f"{flow_lps:.2f} L/s / {dfu} DFU",
                    dimensions_mm=f"DN{ws_dn}/DN{dr_dn}",
                    code_reference="IS 1172:1993 / IS 2065:1983 / IS 1742:1983",
                )
            )
            eq_idx += 1

        # Mandatory local exhaust extraction (STP, EV, pump room, toilet, DG)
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

            blocks.append(
                PlacedBlock(
                    id=f"EXF-{blk_idx:03d}",
                    discipline=Discipline.PLUMBING,
                    block_name="EXHAUST_FAN",
                    layer="M-EXH-FAN",
                    position=room.centroid,
                    room_id=room.id,
                    tag=f"EXF {int(round(ex_cfm))} CFM ({req.required_ach:.0f} ACH)",
                    attributes={"room_type": room.room_type.value, "ach": req.required_ach, "cfm": round(ex_cfm, 1)},
                )
            )
            blk_idx += 1

            ducts.append(
                DuctSegment(
                    id=f"EDUCT-{duct_idx:03d}",
                    service="exhaust",
                    room_id=room.id,
                    start=room.centroid,
                    end=riser_origin if riser_origin is not None else room.centroid,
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
            "total_exhaust_cfm": round(total_exhaust_cfm, 0),
            "plumbing_shafts": len(shafts),
        },
    )
