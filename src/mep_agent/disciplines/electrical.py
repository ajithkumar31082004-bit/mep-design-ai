"""Deterministic Electrical engineering & Solar PV coordination engine.

Covers:
- Connected & demand load calculation (W/m2 per ECBC / NEC 220)
- 3-phase balanced panel schedules (R / Y / B / 3PH)
- Breaker & copper cable sizing via NEC Table 310.16 (75°C)
- Voltage drop verification
- Perforated cable tray routing from electrical room to zones
- Solar PV terrace layout strictly respecting the 1/3 terrace exclusion zone
"""

from __future__ import annotations

import math
from shapely.geometry import box
from mep_agent.geometry import room_polygon
from mep_agent.models import (
    CircuitScheduleRow,
    Discipline,
    DisciplineResult,
    EquipmentItem,
    LinearRun,
    PlacedBlock,
    Point2D,
    RoomType,
    SpatialModel,
)
from mep_agent.references import nec_electrical as ref


def _safe_panel_offset(origin: Point2D, dx: float, dy: float, room_poly_obj) -> Point2D:
    """Offset a panel block position while keeping it inside its host room polygon."""
    from shapely.geometry import Point
    cand = Point(origin.x + dx, origin.y + dy)
    if room_poly_obj is not None and room_poly_obj.contains(cand):
        return Point2D(x=round(cand.x, 4), y=round(cand.y, 4))
    cand_neg = Point(origin.x - dx, origin.y - dy)
    if room_poly_obj is not None and room_poly_obj.contains(cand_neg):
        return Point2D(x=round(cand_neg.x, 4), y=round(cand_neg.y, 4))
    return origin


def run_electrical(
    spatial: SpatialModel,
    hvac_equipment: list[EquipmentItem] | None = None,
    plumbing_equipment: list[EquipmentItem] | None = None,
) -> DisciplineResult:
    equipment: list[EquipmentItem] = []
    blocks: list[PlacedBlock] = []
    linear_runs: list[LinearRun] = []
    circuits: list[CircuitScheduleRow] = []

    elec_rooms = spatial.rooms_of_type(RoomType.ELECTRICAL_ROOM)
    ahu_rooms = spatial.rooms_of_type(RoomType.AHU_ROOM)
    elec_room = elec_rooms[0] if elec_rooms else None
    elec_poly = room_polygon(elec_room) if elec_room else None
    panel_origin = elec_room.centroid if elec_room else Point2D(x=1.0, y=1.0)
    panel_id = "MDB-01"
    hvac_mcc_id = "HVAC-MCC"
    ess_panel_id = "ESS-FS-PNL"

    blocks.append(
        PlacedBlock(
            id=panel_id,
            discipline=Discipline.ELECTRICAL,
            block_name="DB_PANEL",
            layer="E-POWR-PNL",
            position=panel_origin,
            room_id=elec_room.id if elec_room else None,
            tag=f"{panel_id} (415V 3PH)",
        )
    )

    phases = ["R", "Y", "B"]
    phase_kw = {"R": 0.0, "Y": 0.0, "B": 0.0}
    total_connected_kw = 0.0
    total_demand_kw = 0.0
    ckt_idx = 1
    blk_idx = 1
    eq_idx = 1

    for room in spatial.rooms:
        prof = ref.get_electrical_profile(room.room_type)
        connected_w = room.area_m2 * (prof.lighting_w_m2 + prof.small_power_w_m2)
        if connected_w <= 0:
            continue
        connected_kw = round(connected_w / 1000.0, 2)
        demand_kw = round(connected_kw * prof.demand_factor, 2)
        total_connected_kw += connected_kw
        total_demand_kw += demand_kw

        is_3ph = prof.three_phase or demand_kw >= 7.0
        voltage_v = ref.THREE_PHASE_VOLTAGE_V if is_3ph else ref.SINGLE_PHASE_VOLTAGE_V
        if is_3ph:
            phase = "3PH"
            current_a = (demand_kw * 1000.0) / ((3.0 ** 0.5) * voltage_v * prof.power_factor)
            for p in phases:
                phase_kw[p] += demand_kw / 3.0
        else:
            # Assign single-phase circuit to least loaded phase for automatic balancing
            phase = min(phases, key=lambda p: phase_kw[p])
            current_a = (demand_kw * 1000.0) / (voltage_v * prof.power_factor)
            phase_kw[phase] += demand_kw

        breaker_a, cable_mm2, awg, ampacity = ref.select_breaker_and_cable(current_a, continuous=True)
        run_len = max(
            10.0,
            math.hypot(room.centroid.x - panel_origin.x, room.centroid.y - panel_origin.y) * 1.25,
        )
        vd_pct = ref.estimate_voltage_drop_pct(current_a, run_len, cable_mm2, voltage_v, is_3ph)
        load_ratio_pct = round((current_a / breaker_a) * 100.0, 1)

        circuits.append(
            CircuitScheduleRow(
                circuit_id=f"CKT-{ckt_idx:03d}",
                panel_id=panel_id,
                room_id=room.id,
                room_name=room.name,
                load_type="3PH Power/Lighting" if is_3ph else "1PH Lighting/Power",
                connected_kw=connected_kw,
                demand_factor=prof.demand_factor,
                demand_kw=demand_kw,
                phase=phase,  # type: ignore[arg-type]
                voltage_v=voltage_v,
                power_factor=prof.power_factor,
                current_a=round(current_a, 2),
                breaker_a=breaker_a,
                cable_size_mm2=f"{cable_mm2} ({awg})",
                cable_ampacity_a=ampacity,
                voltage_drop_pct=vd_pct,
                load_ratio_pct=load_ratio_pct,
                code_reference=f"{prof.reference} / NEC Table 310.16",
                feeder_class="normal",
                fire_alarm_shutdown=False,
                sub_metered=False,
                cable_spec="FRLS Cu",
            )
        )
        ckt_idx += 1

        # Orthogonal cable tray routing from MDB to room centroid (low band: CH+40 to CH+100)
        ceiling_mm = room.ceiling_height_m * 1000.0
        if room.room_type != RoomType.ELECTRICAL_ROOM:
            tray_w = ref.select_cable_tray_width_mm(1, demand_kw)
            knee = Point2D(x=room.centroid.x, y=panel_origin.y)
            linear_runs.append(
                LinearRun(
                    id=f"CT-{ckt_idx:03d}",
                    discipline=Discipline.ELECTRICAL,
                    service="cable_tray",
                    layer="E-CABLE-TRAY",
                    points=[panel_origin, knee, room.centroid],
                    size_label=f"{tray_w}x60mm",
                    tag=f"{tray_w}mm ELECTRICAL CABLE TRAY ({cable_mm2}mm2 Cu)",
                    room_id=room.id,
                    elevation_mm=round(ceiling_mm + 55.0, 1),
                    outer_width_mm=float(tray_w),
                    outer_height_mm=40.0,
                )
            )

        # Lumen-method lighting layout (fixtures, wall switch, and lighting conduit loop)
        ltg_prof = ref.get_lighting_profile(room.room_type)
        if ltg_prof is not None:
            from mep_agent.geometry import generate_fixed_count_points
            n_fix, achieved_lux, ltg_w = ref.calculate_lumen_fixtures(room.area_m2, ltg_prof)
            ltg_pts = generate_fixed_count_points(room, n_fix, spatial.columns)
            for pt in ltg_pts:
                blocks.append(
                    PlacedBlock(
                        id=f"LTG-{blk_idx:03d}",
                        discipline=Discipline.ELECTRICAL,
                        block_name=ltg_prof.luminaire_block,
                        layer="E-LTG-FIXT",
                        position=pt,
                        room_id=room.id,
                        tag=f"{ltg_prof.luminaire_watts:.0f}W",
                        attributes={"lux_target": ltg_prof.target_lux, "watts": ltg_prof.luminaire_watts, "lumens": ltg_prof.luminaire_lumens},
                    )
                )
                blk_idx += 1

            rpoly = room_polygon(room)
            minx, miny, maxx, maxy = rpoly.bounds
            sw_pt = Point2D(x=round(min(maxx - 0.35, max(minx + 0.35, minx + 0.45)), 4), y=round(room.centroid.y, 4))
            blocks.append(
                PlacedBlock(
                    id=f"SW-{blk_idx:03d}",
                    discipline=Discipline.ELECTRICAL,
                    block_name="SWITCH_1GANG",
                    layer="E-LTG-SWCH",
                    position=sw_pt,
                    room_id=room.id,
                    tag="SW",
                    attributes={"mounting_height_m": 1.2, "controls_fixtures": n_fix},
                )
            )
            blk_idx += 1

            ordered_ltg = [sw_pt] + sorted(ltg_pts, key=lambda p: (round(p.y, 1), p.x))
            is_em_ltg = room.room_type in (RoomType.STAIRCASE, RoomType.CORRIDOR, RoomType.REFUGE_FLOOR, RoomType.LIFT_CORE)
            ltg_ckt_tag = f"ELDB-C{ckt_idx - 1}" if is_em_ltg else f"LDB-{phase if phase != '3PH' else 'R'}{ckt_idx - 1}"
            if len(ordered_ltg) >= 2:
                linear_runs.append(
                    LinearRun(
                        id=f"LCIRC-{ckt_idx:03d}",
                        discipline=Discipline.ELECTRICAL,
                        service="lighting_conduit",
                        layer="E-LTG-CIRC",
                        points=ordered_ltg,
                        size_label="20mm PVC",
                        tag=ltg_ckt_tag,
                        room_id=room.id,
                        elevation_mm=round(ceiling_mm + 20.0, 1),
                        outer_width_mm=20.0,
                        outer_height_mm=20.0,
                    )
                )

            equipment.append(
                EquipmentItem(
                    tag=f"LTG-{eq_idx:03d}",
                    discipline=Discipline.ELECTRICAL,
                    category="Lighting Layout (Lumen Method)",
                    description=f"{ltg_prof.luminaire_label} ({n_fix} nos, {ltg_prof.target_lux:.0f} lux target / {achieved_lux:.0f} lux achieved)",
                    room_id=room.id,
                    room_name=room.name,
                    quantity=n_fix,
                    position_x_m=room.centroid.x,
                    position_y_m=room.centroid.y,
                    capacity=f"{achieved_lux:.0f} lux / {ltg_w:.0f} W",
                    electrical_load_kw=round(ltg_w / 1000.0, 3),
                    dimensions_mm="600x600" if ltg_prof.luminaire_block == "LIGHT_FIXTURE_600" else "LED",
                    code_reference=ltg_prof.reference,
                    notes=f"UF={ltg_prof.utilization_factor}, MF={ltg_prof.maintenance_factor}, controlled by 1-gang switch @ 1.2m AFFL",
                )
            )
            eq_idx += 1

        equipment.append(
            EquipmentItem(
                tag=f"E-DB-{eq_idx:03d}",
                discipline=Discipline.ELECTRICAL,
                category="Electrical Circuit / Feeder",
                description=f"{room.name} - {breaker_a}A {'3P' if is_3ph else '1P'} breaker, {cable_mm2} mm2 Cu",
                room_id=room.id,
                room_name=room.name,
                quantity=1,
                position_x_m=room.centroid.x,
                position_y_m=room.centroid.y,
                capacity=f"{demand_kw:.2f} kW / {current_a:.1f} A ({phase})",
                electrical_load_kw=demand_kw,
                dimensions_mm=f"{cable_mm2} mm2",
                code_reference="NEC Table 310.16 / ECBC 2017",
                notes=f"Voltage drop {vd_pct:.2f}%, breaker load {load_ratio_pct:.1f}%",
            )
        )
        eq_idx += 1

    mdb_general_connected_kw = round(total_connected_kw, 2)
    mdb_general_demand_kw = round(total_demand_kw, 2)

    # Option 2: Segregate mechanical loads onto HVAC-MCC (sub-metered, fire-shutdown)
    # and life-safety fans (SPF, JF) onto ESS-FS-PNL (fire-survival, NO shutdown).
    mech_items = list(hvac_equipment or []) + list(plumbing_equipment or [])
    hvac_normal_items = [
        item for item in mech_items
        if item.electrical_load_kw > 0 and item.category in (
            "Air Handling Unit (AHU)",
            "Mandatory Local Exhaust",
        )
    ]
    essential_fs_items = [
        item for item in mech_items
        if item.electrical_load_kw > 0 and item.category in (
            "Staircase Pressurization",
            "Basement Jet Fan Ventilation",
        )
    ]

    hvac_mcc_connected_kw = 0.0
    hvac_mcc_demand_kw = 0.0
    essential_fs_kw = 0.0

    if hvac_normal_items:
        if ahu_rooms:
            ahu_room = ahu_rooms[0]
            mcc_origin = _safe_panel_offset(ahu_room.centroid, 1.0, 0.0, room_polygon(ahu_room))
            mcc_room_id = ahu_room.id
            mcc_room_name = ahu_room.name
        else:
            mcc_origin = _safe_panel_offset(panel_origin, 1.2, 0.0, elec_poly)
            mcc_room_id = elec_room.id if elec_room else "ELEC"
            mcc_room_name = elec_room.name if elec_room else "Electrical Room"

        blocks.append(
            PlacedBlock(
                id=hvac_mcc_id,
                discipline=Discipline.ELECTRICAL,
                block_name="DB_PANEL",
                layer="E-POWR-PNL",
                position=mcc_origin,
                room_id=mcc_room_id,
                tag=f"{hvac_mcc_id} (SUB-METERED / FA-SHDN)",
                attributes={
                    "panel_role": "hvac_mcc",
                    "sub_metered": True,
                    "fire_alarm_shutdown": True,
                    "fed_from": panel_id,
                },
            )
        )

        for item in hvac_normal_items:
            kw = round(item.electrical_load_kw, 2)
            hvac_mcc_connected_kw += kw
            hvac_mcc_demand_kw += kw
            pf = 0.85
            current_a = (kw * 1000.0) / ((3.0 ** 0.5) * ref.THREE_PHASE_VOLTAGE_V * pf)
            breaker_a, cable_mm2, awg, ampacity = ref.select_breaker_and_cable(current_a, continuous=True)
            run_len = max(
                10.0,
                math.hypot((item.position_x_m or mcc_origin.x) - mcc_origin.x, (item.position_y_m or mcc_origin.y) - mcc_origin.y) * 1.25,
            )
            vd_pct = ref.estimate_voltage_drop_pct(current_a, run_len, cable_mm2, ref.THREE_PHASE_VOLTAGE_V, True)
            load_ratio_pct = round((current_a / breaker_a) * 100.0, 1)

            circuits.append(
                CircuitScheduleRow(
                    circuit_id=f"MCC-{ckt_idx:03d}",
                    panel_id=hvac_mcc_id,
                    room_id=item.room_id,
                    room_name=f"{item.tag} ({item.room_name})",
                    load_type=f"HVAC Normal - {item.category}",
                    connected_kw=kw,
                    demand_factor=1.0,
                    demand_kw=kw,
                    phase="3PH",
                    voltage_v=ref.THREE_PHASE_VOLTAGE_V,
                    power_factor=pf,
                    current_a=round(current_a, 2),
                    breaker_a=breaker_a,
                    cable_size_mm2=f"{cable_mm2} ({awg})",
                    cable_ampacity_a=ampacity,
                    voltage_drop_pct=vd_pct,
                    load_ratio_pct=load_ratio_pct,
                    code_reference="NEC 430 / 440 / ECBC 2017 BMS Sub-Metering",
                    feeder_class="hvac_normal",
                    fire_alarm_shutdown=True,
                    sub_metered=True,
                    cable_spec="FRLS Cu",
                )
            )
            ckt_idx += 1

        hvac_mcc_connected_kw = round(hvac_mcc_connected_kw, 2)
        hvac_mcc_demand_kw = round(hvac_mcc_demand_kw, 2)
        total_connected_kw += hvac_mcc_connected_kw
        total_demand_kw += hvac_mcc_demand_kw

        # Single bulk 3-phase incomer feeder from MDB-01 -> HVAC-MCC (sub-metered)
        mcc_pf = 0.85
        incomer_a = (hvac_mcc_demand_kw * 1000.0) / ((3.0 ** 0.5) * ref.THREE_PHASE_VOLTAGE_V * mcc_pf)
        inc_brk, inc_mm2, inc_awg, inc_amp = ref.select_breaker_and_cable(incomer_a, continuous=True)
        inc_len = max(10.0, math.hypot(mcc_origin.x - panel_origin.x, mcc_origin.y - panel_origin.y) * 1.25)
        inc_vd = ref.estimate_voltage_drop_pct(incomer_a, inc_len, inc_mm2, ref.THREE_PHASE_VOLTAGE_V, True)
        inc_ratio = round((incomer_a / inc_brk) * 100.0, 1)
        for p in phases:
            phase_kw[p] += hvac_mcc_demand_kw / 3.0

        circuits.append(
            CircuitScheduleRow(
                circuit_id=f"CKT-{ckt_idx:03d}",
                panel_id=panel_id,
                room_id=mcc_room_id,
                room_name=f"{hvac_mcc_id} Bulk Incomer ({mcc_room_name})",
                load_type="HVAC-MCC Bulk Incomer (Sub-Metered)",
                connected_kw=hvac_mcc_connected_kw,
                demand_factor=1.0,
                demand_kw=hvac_mcc_demand_kw,
                phase="3PH",
                voltage_v=ref.THREE_PHASE_VOLTAGE_V,
                power_factor=mcc_pf,
                current_a=round(incomer_a, 2),
                breaker_a=inc_brk,
                cable_size_mm2=f"{inc_mm2} ({inc_awg})",
                cable_ampacity_a=inc_amp,
                voltage_drop_pct=inc_vd,
                load_ratio_pct=inc_ratio,
                code_reference="NEC Table 310.16 / ECBC 2017 Sub-Metering",
                feeder_class="hvac_normal",
                fire_alarm_shutdown=True,
                sub_metered=True,
                cable_spec="FRLS Cu (BMS Energy Meter)",
            )
        )
        ckt_idx += 1

        inc_tray_w = ref.select_cable_tray_width_mm(1, hvac_mcc_demand_kw)
        linear_runs.append(
            LinearRun(
                id=f"CT-MCC-{ckt_idx:03d}",
                discipline=Discipline.ELECTRICAL,
                service="cable_tray_hvac_mcc",
                layer="E-CABLE-TRAY",
                points=[panel_origin, Point2D(x=mcc_origin.x, y=panel_origin.y), mcc_origin],
                size_label=f"{inc_tray_w}x60mm",
                tag=f"BULK INCOMER TO {hvac_mcc_id} ({inc_mm2}mm2 Cu, SUB-METERED)",
                room_id=mcc_room_id,
                elevation_mm=round(spatial.default_ceiling_height_m * 1000.0 + 55.0, 1),
                outer_width_mm=float(inc_tray_w),
                outer_height_mm=40.0,
                metadata={"sub_metered": True, "fire_alarm_shutdown": True},
            )
        )

        equipment.append(
            EquipmentItem(
                tag=hvac_mcc_id,
                discipline=Discipline.ELECTRICAL,
                category="HVAC Motor Control Center (MCC)",
                description=f"Dedicated 415V 3PH HVAC-MCC ({len(hvac_normal_items)} feeders, {inc_brk}A bulk incomer from {panel_id})",
                room_id=mcc_room_id,
                room_name=mcc_room_name,
                quantity=1,
                position_x_m=mcc_origin.x,
                position_y_m=mcc_origin.y,
                capacity=f"{hvac_mcc_demand_kw:.2f} kW / {incomer_a:.1f} A (3PH)",
                electrical_load_kw=hvac_mcc_demand_kw,
                dimensions_mm=f"Incomer {inc_mm2} mm2",
                code_reference="ECBC 2017 / IGBC / LEED BMS Sub-Metering",
                notes="Normal HVAC (AHU/TFA/exhaust). Fire-alarm shutdown interlock ENABLED; life-safety fans excluded.",
            )
        )
        eq_idx += 1

    if essential_fs_items:
        ess_origin = _safe_panel_offset(panel_origin, -1.1, 0.0, elec_poly)
        ess_room_id = elec_room.id if elec_room else "ELEC"
        ess_room_name = elec_room.name if elec_room else "Electrical Room"

        blocks.append(
            PlacedBlock(
                id=ess_panel_id,
                discipline=Discipline.ELECTRICAL,
                block_name="DB_PANEL",
                layer="E-POWR-PNL",
                position=ess_origin,
                room_id=ess_room_id,
                tag=f"{ess_panel_id} (ESSENTIAL / FS-2HR)",
                attributes={
                    "panel_role": "essential_fire_survival",
                    "sub_metered": False,
                    "fire_alarm_shutdown": False,
                    "cable_spec": "Fire-Survival (FS) 2hr Cu",
                },
            )
        )

        for item in essential_fs_items:
            kw = round(item.electrical_load_kw, 2)
            essential_fs_kw += kw
            pf = 0.85
            current_a = (kw * 1000.0) / ((3.0 ** 0.5) * ref.THREE_PHASE_VOLTAGE_V * pf)
            breaker_a, cable_mm2, awg, ampacity = ref.select_breaker_and_cable(current_a, continuous=True)
            tx = item.position_x_m if item.position_x_m is not None else ess_origin.x
            ty = item.position_y_m if item.position_y_m is not None else ess_origin.y
            run_len = max(10.0, math.hypot(tx - ess_origin.x, ty - ess_origin.y) * 1.25)
            vd_pct = ref.estimate_voltage_drop_pct(current_a, run_len, cable_mm2, ref.THREE_PHASE_VOLTAGE_V, True)
            load_ratio_pct = round((current_a / breaker_a) * 100.0, 1)

            circuits.append(
                CircuitScheduleRow(
                    circuit_id=f"ESS-{ckt_idx:03d}",
                    panel_id=ess_panel_id,
                    room_id=item.room_id,
                    room_name=f"{item.tag} ({item.room_name})",
                    load_type=f"Essential / Fire-Survival - {item.category}",
                    connected_kw=kw,
                    demand_factor=1.0,
                    demand_kw=kw,
                    phase="3PH",
                    voltage_v=ref.THREE_PHASE_VOLTAGE_V,
                    power_factor=pf,
                    current_a=round(current_a, 2),
                    breaker_a=breaker_a,
                    cable_size_mm2=f"{cable_mm2} ({awg})",
                    cable_ampacity_a=ampacity,
                    voltage_drop_pct=vd_pct,
                    load_ratio_pct=load_ratio_pct,
                    code_reference="NBC 2016 Part 4 / IS 732 (Fire-Survival Feeder)",
                    feeder_class="essential_fire_survival",
                    fire_alarm_shutdown=False,
                    sub_metered=False,
                    cable_spec="Fire-Survival (FS) 2hr Cu",
                )
            )
            ckt_idx += 1

            linear_runs.append(
                LinearRun(
                    id=f"CT-ESS-{ckt_idx:03d}",
                    discipline=Discipline.ELECTRICAL,
                    service="cable_tray_essential_fs",
                    layer="E-CABLE-TRAY",
                    points=[ess_origin, Point2D(x=tx, y=ess_origin.y), Point2D(x=tx, y=ty)],
                    size_label="150x60mm",
                    tag=f"FS-2HR ESSENTIAL FEEDER ({item.tag})",
                    room_id=item.room_id,
                    elevation_mm=round(spatial.default_ceiling_height_m * 1000.0 + 55.0, 1),
                    outer_width_mm=150.0,
                    outer_height_mm=40.0,
                    metadata={"fire_alarm_shutdown": False, "cable_spec": "Fire-Survival (FS) 2hr Cu"},
                )
            )

        essential_fs_kw = round(essential_fs_kw, 2)
        equipment.append(
            EquipmentItem(
                tag=ess_panel_id,
                discipline=Discipline.ELECTRICAL,
                category="Essential / Fire-Survival Panel",
                description=f"415V 3PH Life-Safety Mechanical Panel ({len(essential_fs_items)} FS-2hr feeders, DG-backed)",
                room_id=ess_room_id,
                room_name=ess_room_name,
                quantity=1,
                position_x_m=ess_origin.x,
                position_y_m=ess_origin.y,
                capacity=f"{essential_fs_kw:.2f} kW (3PH Essential)",
                electrical_load_kw=essential_fs_kw,
                dimensions_mm="FS-2hr Cu",
                code_reference="NBC 2016 Part 4 / BS EN 12101-6",
                notes="EXCLUDED from normal HVAC fire-alarm shutdown (SPF & fire-mode jet fans stay active in fire mode).",
            )
        )
        eq_idx += 1

    # Main cable tray header sizing
    mdb_circuits = [c for c in circuits if c.panel_id == panel_id]
    main_tray_w = ref.select_cable_tray_width_mm(len(mdb_circuits), total_demand_kw)

    # Solar PV coordination on terrace (strict 1/3 terrace exclusion rule)
    solar_kwp = 0.0
    solar_panel_count = 0
    solar_coverage_fraction = 0.0
    for terrace in spatial.rooms_of_type(RoomType.TERRACE):
        poly = room_polygon(terrace)
        minx, miny, maxx, maxy = poly.bounds
        w = maxx - minx
        h = maxy - miny
        # Reserve right/east 1/3 of terrace width strictly as excluded zone (access/fire/OHT/MEP)
        usable_maxx = minx + w * (1.0 - ref.TERRACE_EXCLUSION_FRACTION)
        usable_zone = poly.intersection(box(minx, miny, usable_maxx, maxy))
        excluded_zone = poly.intersection(box(usable_maxx, miny, maxx, maxy))

        # Draw excluded zone boundary line
        if not excluded_zone.is_empty and excluded_zone.geom_type == "Polygon":
            ex_coords = [Point2D(x=round(x, 4), y=round(y, 4)) for x, y in excluded_zone.exterior.coords]
            linear_runs.append(
                LinearRun(
                    id=f"PV-EXCL-{eq_idx:03d}",
                    discipline=Discipline.ELECTRICAL,
                    service="solar_exclusion",
                    layer="E-SOLAR-EXCL",
                    points=ex_coords,
                    size_label="1/3 EXCLUSION",
                    tag="SOLAR PV 1/3 EXCLUSION ZONE",
                    room_id=terrace.id,
                    metadata={"excluded_area_m2": round(excluded_zone.area, 2), "terrace_area_m2": round(terrace.area_m2, 2)},
                )
            )

        # Tile 550 Wp panels inside usable 2/3 zone only
        pw = ref.SOLAR_PANEL_LENGTH_M
        ph = ref.SOLAR_PANEL_WIDTH_M + ref.SOLAR_ROW_PITCH_MARGIN_M
        placed_in_terrace = 0
        x = minx + pw * 0.6
        while x + pw * 0.5 <= usable_maxx - 0.3:
            y = miny + ref.SOLAR_PANEL_WIDTH_M * 0.6
            while y + ref.SOLAR_PANEL_WIDTH_M * 0.5 <= maxy - 0.3:
                panel_box = box(
                    x - ref.SOLAR_PANEL_LENGTH_M / 2.0,
                    y - ref.SOLAR_PANEL_WIDTH_M / 2.0,
                    x + ref.SOLAR_PANEL_LENGTH_M / 2.0,
                    y + ref.SOLAR_PANEL_WIDTH_M / 2.0,
                )
                if usable_zone.contains(panel_box):
                    blocks.append(
                        PlacedBlock(
                            id=f"PV-{blk_idx:03d}",
                            discipline=Discipline.ELECTRICAL,
                            block_name="SOLAR_PV_PANEL",
                            layer="E-SOLAR-PV",
                            position=Point2D(x=round(x, 4), y=round(y, 4)),
                            room_id=terrace.id,
                            tag="550Wp PV",
                            attributes={
                                "wp": ref.SOLAR_PANEL_WP,
                                "width_m": ref.SOLAR_PANEL_LENGTH_M,
                                "height_m": ref.SOLAR_PANEL_WIDTH_M,
                            },
                        )
                    )
                    blk_idx += 1
                    placed_in_terrace += 1
                y += ph
            x += pw + 0.15

        t_kwp = round((placed_in_terrace * ref.SOLAR_PANEL_WP) / 1000.0, 2)
        solar_kwp += t_kwp
        solar_panel_count += placed_in_terrace
        panel_area = placed_in_terrace * ref.SOLAR_PANEL_WIDTH_M * ref.SOLAR_PANEL_LENGTH_M
        solar_coverage_fraction = round(panel_area / max(terrace.area_m2, 1.0), 3)
        equipment.append(
            EquipmentItem(
                tag=f"PV-ARR-{eq_idx:03d}",
                discipline=Discipline.ELECTRICAL,
                category="Solar PV Array",
                description=f"{placed_in_terrace}x 550 Wp mono-PERC modules (1/3 terrace excluded)",
                room_id=terrace.id,
                room_name=terrace.name,
                quantity=placed_in_terrace,
                position_x_m=round((minx + usable_maxx) / 2.0, 4),
                position_y_m=terrace.centroid.y,
                capacity=f"{t_kwp:.2f} kWp",
                dimensions_mm="2280x1130/mod",
                code_reference="NBC 2016 / 1/3 Terrace Exclusion Rule",
                notes=f"Excluded {excluded_zone.area:.1f} m2 ({(excluded_zone.area / terrace.area_m2)*100:.1f}% of terrace)",
            )
        )
        eq_idx += 1

    # Add MDB main panel entry
    equipment.insert(
        0,
        EquipmentItem(
            tag=panel_id,
            discipline=Discipline.ELECTRICAL,
            category="Main Distribution Board",
            description=(
                f"3-Phase 415V MDB ({len(mdb_circuits)} circuits incl. {hvac_mcc_id} bulk incomer, "
                f"main tray {main_tray_w}x100 mm)"
                if hvac_normal_items
                else f"3-Phase 415V MDB ({len(mdb_circuits)} circuits, main tray {main_tray_w}x100 mm)"
            ),
            room_id=elec_room.id if elec_room else "ELEC",
            room_name=elec_room.name if elec_room else "Electrical Room",
            quantity=1,
            position_x_m=panel_origin.x,
            position_y_m=panel_origin.y,
            capacity=f"Conn {total_connected_kw:.2f} kW / Dem {total_demand_kw:.2f} kW",
            electrical_load_kw=round(total_demand_kw, 2),
            dimensions_mm=f"Tray {main_tray_w}x100",
            code_reference="NEC 2023 / NBC 2016 Part 8 Sec 2",
            notes=(
                f"Gen {mdb_general_demand_kw:.2f} kW + HVAC-MCC bulk {hvac_mcc_demand_kw:.2f} kW | "
                f"Phase balance: R={phase_kw['R']:.1f} kW, Y={phase_kw['Y']:.1f} kW, B={phase_kw['B']:.1f} kW | "
                f"Essential/FS ({ess_panel_id}): {essential_fs_kw:.2f} kW on separate DG-backed bus"
            ),
        ),
    )

    ltg_count = sum(1 for b in blocks if b.block_name in ("LIGHT_FIXTURE_600", "LIGHT_DOWNLIGHT", "LIGHT_INDUSTRIAL"))
    sw_count = sum(1 for b in blocks if b.block_name == "SWITCH_1GANG")
    return DisciplineResult(
        discipline=Discipline.ELECTRICAL,
        equipment=equipment,
        linear_runs=linear_runs,
        blocks=blocks,
        circuits=circuits,
        metrics={
            "connected_kw": round(total_connected_kw, 2),
            "demand_kw": round(total_demand_kw, 2),
            "mdb_general_connected_kw": mdb_general_connected_kw,
            "mdb_general_demand_kw": mdb_general_demand_kw,
            "hvac_mcc_connected_kw": hvac_mcc_connected_kw,
            "hvac_mcc_demand_kw": hvac_mcc_demand_kw,
            "essential_fs_kw": essential_fs_kw,
            "hvac_sub_metered": bool(hvac_normal_items),
            "main_tray_width_mm": main_tray_w,
            "circuit_count": len(circuits),
            "mdb_circuit_count": len(mdb_circuits),
            "lighting_fixtures": ltg_count,
            "lighting_switches": sw_count,
            "phase_balance_kw": {k: round(v, 2) for k, v in phase_kw.items()},
            "solar_pv_kwp": round(solar_kwp, 2),
            "solar_panel_count": solar_panel_count,
            "solar_coverage_fraction": solar_coverage_fraction,
        },
    )
