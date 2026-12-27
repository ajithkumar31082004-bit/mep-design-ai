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


def run_electrical(spatial: SpatialModel) -> DisciplineResult:
    equipment: list[EquipmentItem] = []
    blocks: list[PlacedBlock] = []
    linear_runs: list[LinearRun] = []
    circuits: list[CircuitScheduleRow] = []

    elec_rooms = spatial.rooms_of_type(RoomType.ELECTRICAL_ROOM)
    panel_origin = elec_rooms[0].centroid if elec_rooms else Point2D(x=1.0, y=1.0)
    panel_id = "MDB-01"

    blocks.append(
        PlacedBlock(
            id=panel_id,
            discipline=Discipline.ELECTRICAL,
            block_name="DB_PANEL",
            layer="E-POWR-PNL",
            position=panel_origin,
            room_id=elec_rooms[0].id if elec_rooms else None,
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
            )
        )
        ckt_idx += 1

        # Orthogonal cable tray routing from MDB to room centroid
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
                    size_label=f"{tray_w}x100mm",
                    tag=f"CT {tray_w}mm ({cable_mm2}mm2 Cu)",
                    room_id=room.id,
                )
            )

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

    # Main cable tray header sizing
    main_tray_w = ref.select_cable_tray_width_mm(len(circuits), total_demand_kw)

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
            description=f"3-Phase 415V MDB ({len(circuits)} circuits, main tray {main_tray_w}x100 mm)",
            room_id=elec_rooms[0].id if elec_rooms else "ELEC",
            room_name=elec_rooms[0].name if elec_rooms else "Electrical Room",
            quantity=1,
            position_x_m=panel_origin.x,
            position_y_m=panel_origin.y,
            capacity=f"Conn {total_connected_kw:.2f} kW / Dem {total_demand_kw:.2f} kW",
            electrical_load_kw=round(total_demand_kw, 2),
            dimensions_mm=f"Tray {main_tray_w}x100",
            code_reference="NEC 2023 / NBC 2016 Part 8 Sec 2",
            notes=f"Phase balance: R={phase_kw['R']:.1f} kW, Y={phase_kw['Y']:.1f} kW, B={phase_kw['B']:.1f} kW",
        ),
    )

    return DisciplineResult(
        discipline=Discipline.ELECTRICAL,
        equipment=equipment,
        linear_runs=linear_runs,
        blocks=blocks,
        circuits=circuits,
        metrics={
            "connected_kw": round(total_connected_kw, 2),
            "demand_kw": round(total_demand_kw, 2),
            "main_tray_width_mm": main_tray_w,
            "circuit_count": len(circuits),
            "phase_balance_kw": {k: round(v, 2) for k, v in phase_kw.items()},
            "solar_pv_kwp": round(solar_kwp, 2),
            "solar_panel_count": solar_panel_count,
            "solar_coverage_fraction": solar_coverage_fraction,
        },
    )
