"""Automated QA/QC & backtesting verification loop against hardcoded building codes."""

from __future__ import annotations

import math
from shapely.geometry import Point, Polygon, box

from mep_agent.models import (
    Discipline,
    MEPDesignOutput,
    RoomType,
    ValidationIssue,
    ValidationReport,
    ValidationSeverity,
)
from mep_agent.references import ashrae_hvac as hvac_ref
from mep_agent.references import is_fire as fire_ref
from mep_agent.references import is_plumbing as plumbing_ref
from mep_agent.references import nec_electrical as elec_ref


def run_qaqc(design: MEPDesignOutput) -> ValidationReport:
    """Execute deterministic boundary, collision, void, velocity, load, exhaust, and code checks."""
    spatial = design.spatial_model
    issues: list[ValidationIssue] = []
    checks_run = 0
    issue_seq = 1

    def add_issue(
        severity: ValidationSeverity,
        discipline: Discipline,
        rule_code: str,
        message: str,
        element_id: str | None = None,
        room_id: str | None = None,
        location=None,
        measured=None,
        limit=None,
    ) -> None:
        nonlocal issue_seq
        issues.append(
            ValidationIssue(
                check_id=f"QA-{issue_seq:04d}",
                severity=severity,
                discipline=discipline,
                rule_code=rule_code,
                message=message,
                element_id=element_id,
                room_id=room_id,
                location=location,
                measured_value=measured,
                limit_value=limit,
            )
        )
        issue_seq += 1

    floor_poly = Polygon(spatial.floor_plate).buffer(0.05) if spatial.floor_plate else None
    col_polys = [(c.id, Polygon(c.polygon_coords)) for c in spatial.columns]

    # 1. Boundary & Column Collision Checks for all placed blocks
    for disc, res in design.results.items():
        for blk in res.blocks:
            pt = Point(blk.position.x, blk.position.y)
            checks_run += 1
            if floor_poly is not None and not floor_poly.contains(pt):
                add_issue(
                    ValidationSeverity.ERROR,
                    disc,
                    "BND-001",
                    f"Block '{blk.id}' ({blk.block_name}) lies outside the floor plate boundary.",
                    element_id=blk.id,
                    room_id=blk.room_id,
                    location=blk.position,
                    measured=f"({blk.position.x}, {blk.position.y})",
                    limit="Inside floor plate",
                )
            checks_run += 1
            for col_id, cpoly in col_polys:
                if cpoly.contains(pt):
                    add_issue(
                        ValidationSeverity.ERROR,
                        disc,
                        "CLASH-COL-001",
                        f"Block '{blk.id}' ({blk.block_name}) collides with structural column '{col_id}'.",
                        element_id=blk.id,
                        room_id=blk.room_id,
                        location=blk.position,
                        measured=col_id,
                        limit="Clear of column",
                    )

        # Duct boundary, velocity, and ceiling void checks
        for duct in res.ducts:
            checks_run += 1
            if floor_poly is not None:
                p_start = Point(duct.start.x, duct.start.y)
                p_end = Point(duct.end.x, duct.end.y)
                if not floor_poly.contains(p_start) or not floor_poly.contains(p_end):
                    add_issue(
                        ValidationSeverity.ERROR,
                        disc,
                        "BND-002",
                        f"Duct '{duct.id}' endpoint lies outside the floor plate boundary.",
                        element_id=duct.id,
                        room_id=duct.room_id,
                        location=duct.start,
                    )

            # Velocity check (> 7.0 m/s main / > 4.5 m/s branch)
            checks_run += 1
            is_main = duct.airflow_cfm >= 1500.0
            vel_limit = hvac_ref.MAX_MAIN_DUCT_VELOCITY_MS if is_main else hvac_ref.MAX_BRANCH_DUCT_VELOCITY_MS
            if duct.velocity_ms > hvac_ref.MAX_MAIN_DUCT_VELOCITY_MS:
                add_issue(
                    ValidationSeverity.ERROR,
                    disc,
                    "HVAC-VEL-001",
                    f"Duct '{duct.id}' velocity {duct.velocity_ms:.2f} m/s exceeds main duct limit ({hvac_ref.MAX_MAIN_DUCT_VELOCITY_MS:.1f} m/s).",
                    element_id=duct.id,
                    room_id=duct.room_id,
                    measured=f"{duct.velocity_ms:.2f} m/s",
                    limit=f"{hvac_ref.MAX_MAIN_DUCT_VELOCITY_MS:.1f} m/s",
                )
            elif not is_main and duct.velocity_ms > vel_limit:
                add_issue(
                    ValidationSeverity.WARNING,
                    disc,
                    "HVAC-VEL-002",
                    f"Branch duct '{duct.id}' velocity {duct.velocity_ms:.2f} m/s exceeds recommended limit ({vel_limit:.1f} m/s).",
                    element_id=duct.id,
                    room_id=duct.room_id,
                    measured=f"{duct.velocity_ms:.2f} m/s",
                    limit=f"{vel_limit:.1f} m/s",
                )

            # Ceiling void compliance check
            checks_run += 1
            required_void = duct.height_mm + 2 * duct.insulation_mm + duct.hanger_clearance_mm
            if required_void > duct.available_void_mm and duct.service in ("supply", "return", "tfa"):
                add_issue(
                    ValidationSeverity.ERROR,
                    disc,
                    "HVAC-VOID-001",
                    f"Duct '{duct.id}' requires {required_void} mm void ({duct.height_mm} + 2*{duct.insulation_mm} + {duct.hanger_clearance_mm}) exceeding available {duct.available_void_mm:.0f} mm ceiling void.",
                    element_id=duct.id,
                    room_id=duct.room_id,
                    measured=f"{required_void} mm",
                    limit=f"{duct.available_void_mm:.0f} mm",
                )

    # 2. Electrical Circuit Load Overages, Ampacity & Voltage Drop Checks
    if Discipline.ELECTRICAL in design.results:
        elec_res = design.results[Discipline.ELECTRICAL]
        for ckt in elec_res.circuits:
            checks_run += 1
            if ckt.load_ratio_pct > 100.0:
                add_issue(
                    ValidationSeverity.ERROR,
                    Discipline.ELECTRICAL,
                    "ELEC-LOAD-001",
                    f"Circuit '{ckt.circuit_id}' ({ckt.room_name}) exceeds breaker rating ({ckt.load_ratio_pct:.1f}%).",
                    element_id=ckt.circuit_id,
                    room_id=ckt.room_id,
                    measured=f"{ckt.load_ratio_pct:.1f}%",
                    limit="<= 100.0%",
                )
            elif ckt.load_ratio_pct > elec_ref.MAX_CONTINUOUS_BREAKER_LOAD_PCT:
                add_issue(
                    ValidationSeverity.WARNING,
                    Discipline.ELECTRICAL,
                    "ELEC-LOAD-002",
                    f"Circuit '{ckt.circuit_id}' ({ckt.room_name}) exceeds 80% continuous loading rule (NEC 210.20).",
                    element_id=ckt.circuit_id,
                    room_id=ckt.room_id,
                    measured=f"{ckt.load_ratio_pct:.1f}%",
                    limit=f"<= {elec_ref.MAX_CONTINUOUS_BREAKER_LOAD_PCT:.0f}%",
                )

            checks_run += 1
            if ckt.cable_ampacity_a < ckt.breaker_a:
                add_issue(
                    ValidationSeverity.ERROR,
                    Discipline.ELECTRICAL,
                    "ELEC-AMP-001",
                    f"Circuit '{ckt.circuit_id}' cable ampacity ({ckt.cable_ampacity_a:.0f} A) is less than breaker ({ckt.breaker_a} A) per NEC Table 310.16.",
                    element_id=ckt.circuit_id,
                    room_id=ckt.room_id,
                    measured=f"{ckt.cable_ampacity_a:.0f} A",
                    limit=f">= {ckt.breaker_a} A",
                )

            checks_run += 1
            if ckt.voltage_drop_pct > elec_ref.MAX_VOLTAGE_DROP_PCT:
                add_issue(
                    ValidationSeverity.WARNING,
                    Discipline.ELECTRICAL,
                    "ELEC-VD-001",
                    f"Circuit '{ckt.circuit_id}' voltage drop {ckt.voltage_drop_pct:.2f}% exceeds recommended {elec_ref.MAX_VOLTAGE_DROP_PCT:.1f}%.",
                    element_id=ckt.circuit_id,
                    room_id=ckt.room_id,
                    measured=f"{ckt.voltage_drop_pct:.2f}%",
                    limit=f"<= {elec_ref.MAX_VOLTAGE_DROP_PCT:.1f}%",
                )

            # Fire-NOC interlock check: life-safety fans must never be on HVAC-MCC or fire-alarm shutdown
            if ckt.feeder_class == "essential_fire_survival" or any(
                tok in ckt.load_type.lower() for tok in ("pressurization", "jet fan")
            ):
                checks_run += 1
                if ckt.panel_id == "HVAC-MCC" or ckt.fire_alarm_shutdown:
                    add_issue(
                        ValidationSeverity.ERROR,
                        Discipline.ELECTRICAL,
                        "ELEC-FS-001",
                        f"Life-safety circuit '{ckt.circuit_id}' ({ckt.room_name}) must not be wired to HVAC-MCC fire-alarm shutdown.",
                        element_id=ckt.circuit_id,
                        room_id=ckt.room_id,
                        measured=f"panel={ckt.panel_id}, fa_shutdown={ckt.fire_alarm_shutdown}",
                        limit="panel=ESS-FS-PNL, fa_shutdown=False",
                    )

        # Verify HVAC-MCC has a matching sub-metered bulk incomer on MDB-01
        mcc_sub_ckts = [c for c in elec_res.circuits if c.panel_id == "HVAC-MCC"]
        if mcc_sub_ckts:
            checks_run += 1
            incomers = [
                c for c in elec_res.circuits
                if c.panel_id == "MDB-01" and "HVAC-MCC" in c.load_type and c.sub_metered
            ]
            if len(incomers) != 1:
                add_issue(
                    ValidationSeverity.ERROR,
                    Discipline.ELECTRICAL,
                    "ELEC-MCC-001",
                    f"Expected exactly 1 sub-metered bulk incomer feeder on MDB-01 for HVAC-MCC, found {len(incomers)}.",
                    element_id="HVAC-MCC",
                    measured=len(incomers),
                    limit="1 sub-metered bulk incomer on MDB-01",
                )

        # Solar PV 1/3 Terrace Exclusion Check
        pv_blocks = [b for b in elec_res.blocks if b.block_name == "SOLAR_PV_PANEL"]
        for terrace in spatial.rooms_of_type(RoomType.TERRACE):
            checks_run += 1
            t_poly = Polygon(terrace.polygon)
            minx, miny, maxx, maxy = t_poly.bounds
            usable_maxx = minx + (maxx - minx) * (1.0 - elec_ref.TERRACE_EXCLUSION_FRACTION)
            excl_zone = t_poly.intersection(box(usable_maxx, miny, maxx, maxy))
            t_pvs = [b for b in pv_blocks if b.room_id == terrace.id]
            for pv in t_pvs:
                if excl_zone.contains(Point(pv.position.x, pv.position.y)):
                    add_issue(
                        ValidationSeverity.ERROR,
                        Discipline.ELECTRICAL,
                        "ELEC-PV-001",
                        f"Solar PV panel '{pv.id}' encroaches on the mandatory 1/3 terrace exclusion zone.",
                        element_id=pv.id,
                        room_id=terrace.id,
                        location=pv.position,
                        measured="Inside 1/3 excluded zone",
                        limit="Outside 1/3 excluded zone",
                    )
            panel_area = len(t_pvs) * elec_ref.SOLAR_PANEL_WIDTH_M * elec_ref.SOLAR_PANEL_LENGTH_M
            cov = panel_area / max(terrace.area_m2, 1.0)
            if cov > (1.0 - elec_ref.TERRACE_EXCLUSION_FRACTION) + 0.001:
                add_issue(
                    ValidationSeverity.ERROR,
                    Discipline.ELECTRICAL,
                    "ELEC-PV-002",
                    f"Solar PV coverage ({cov * 100:.1f}%) exceeds maximum allowed 66.7% (1/3 terrace exclusion).",
                    room_id=terrace.id,
                    measured=f"{cov * 100:.1f}%",
                    limit="<= 66.7%",
                )

    # 3. Missing Mandatory Local Exhausts (STP, EV, Pump Room, Toilet, DG)
    exhaust_room_ids: set[str] = set()
    for res in design.results.values():
        for blk in res.blocks:
            if blk.block_name == "EXHAUST_FAN" and blk.room_id:
                exhaust_room_ids.add(blk.room_id)
        for duct in res.ducts:
            if duct.service == "exhaust":
                exhaust_room_ids.add(duct.room_id)

    for room in spatial.rooms:
        req = plumbing_ref.MANDATORY_LOCAL_EXHAUSTS.get(room.room_type)
        if req is not None and req.mandatory:
            checks_run += 1
            if room.id not in exhaust_room_ids:
                add_issue(
                    ValidationSeverity.ERROR,
                    Discipline.PLUMBING,
                    "EXH-MISS-001",
                    f"Missing mandatory local exhaust ({req.service_label}, {req.required_ach:.0f} ACH) for room '{room.name}'.",
                    room_id=room.id,
                    location=room.centroid,
                    measured="None",
                    limit=f"{req.required_ach:.0f} ACH ({req.reference})",
                )

    # 4. Fire & Safety MCP <= 30 m Travel Check & Sprinkler/Detector Coverage Check
    if Discipline.FIRE in design.results:
        fire_res = design.results[Discipline.FIRE]
        mcps = [b for b in fire_res.blocks if b.block_name == "MCP"]
        if mcps:
            for room in spatial.rooms:
                if room.room_type in (RoomType.PLUMBING_SHAFT, RoomType.TERRACE):
                    continue
                checks_run += 1
                min_dist = min(
                    math.hypot(m.position.x - room.centroid.x, m.position.y - room.centroid.y)
                    for m in mcps
                )
                if min_dist > fire_ref.MCP_MAX_TRAVEL_DISTANCE_M:
                    add_issue(
                        ValidationSeverity.ERROR,
                        Discipline.FIRE,
                        "FIRE-MCP-001",
                        f"Room '{room.name}' nearest MCP is {min_dist:.1f} m away (> {fire_ref.MCP_MAX_TRAVEL_DISTANCE_M:.0f} m max per IS 2189/NBC 2016).",
                        room_id=room.id,
                        location=room.centroid,
                        measured=f"{min_dist:.1f} m",
                        limit=f"<= {fire_ref.MCP_MAX_TRAVEL_DISTANCE_M:.0f} m",
                    )

        det_rooms = {b.room_id for b in fire_res.blocks if b.block_name in ("SMOKE_DETECTOR", "HEAT_DETECTOR", "BEAM_DETECTOR")}
        spr_rooms = {b.room_id for b in fire_res.blocks if b.block_name == "SPRINKLER_HEAD"}
        for room in spatial.rooms:
            det_type, _, _, _ = fire_ref.get_detector_type(room.room_type, room.ceiling_height_m)
            if det_type is not None:
                checks_run += 1
                if room.id not in det_rooms:
                    add_issue(
                        ValidationSeverity.ERROR,
                        Discipline.FIRE,
                        "FIRE-DET-001",
                        f"Missing IS 2189 {det_type} in room '{room.name}'.",
                        room_id=room.id,
                    )
            if fire_ref.get_sprinkler_hazard(room.room_type) is not None:
                checks_run += 1
                if room.id not in spr_rooms:
                    add_issue(
                        ValidationSeverity.WARNING,
                        Discipline.FIRE,
                        "FIRE-SPR-001",
                        f"Missing IS 15105 sprinkler head(s) in room '{room.name}'.",
                        room_id=room.id,
                    )

    # 5. Cross-Discipline Ceiling Clash Check (HVAC ducts vs cable trays vs sprinkler mains vs PHE pipes)
    from shapely.geometry import LineString
    clash_elements: list[tuple[str, Discipline, str, LineString, float, float]] = []
    # Tuple: (element_id, discipline, service_label, buffered_geom, z_bot_mm, z_top_mm)
    for disc, res in design.results.items():
        for duct in res.ducts:
            if duct.elevation_mm is None:
                continue
            if duct.start.x == duct.end.x and duct.start.y == duct.end.y:
                continue
            outer_h = float(duct.height_mm + 2 * duct.insulation_mm)
            half_w_m = (duct.width_mm + 2 * duct.insulation_mm) / 2000.0
            line = LineString([duct.start.as_tuple(), duct.end.as_tuple()]).buffer(max(0.05, half_w_m))
            z_bot = duct.elevation_mm - outer_h / 2.0
            z_top = duct.elevation_mm + outer_h / 2.0
            clash_elements.append((duct.id, disc, f"HVAC duct ({duct.service})", line, z_bot, z_top))

        for run in res.linear_runs:
            if run.elevation_mm is None or len(run.points) < 2:
                continue
            if run.service not in (
                "tfa",
                "cable_tray",
                "cable_tray_hvac_mcc",
                "cable_tray_essential_fs",
                "sprinkler_main",
                "water_cold",
                "water_hot",
                "water_flushing",
                "water_supply",
                "drainage",
                "rainwater",
            ):
                continue
            coords = [p.as_tuple() for p in run.points]
            dedup: list[tuple[float, float]] = [coords[0]]
            for c in coords[1:]:
                if c != dedup[-1]:
                    dedup.append(c)
            if len(dedup) < 2:
                continue
            outer_h = float(run.outer_height_mm or 60.0)
            half_w_m = float(run.outer_width_mm or 100.0) / 2000.0
            line = LineString(dedup).buffer(max(0.04, half_w_m))
            z_bot = run.elevation_mm - outer_h / 2.0
            z_top = run.elevation_mm + outer_h / 2.0
            clash_elements.append((run.id, disc, run.service, line, z_bot, z_top))

    for i in range(len(clash_elements)):
        id1, d1, s1, g1, z1b, z1t = clash_elements[i]
        for j in range(i + 1, len(clash_elements)):
            id2, d2, s2, g2, z2b, z2t = clash_elements[j]
            if d1 == d2:
                continue
            checks_run += 1
            z_overlap = min(z1t, z2t) - max(z1b, z2b)
            if z_overlap <= 0.0:
                continue
            if g1.intersects(g2):
                inter = g1.intersection(g2)
                if inter.area <= 0.001:
                    continue
                rep = inter.representative_point()
                from mep_agent.models import Point2D
                sev = ValidationSeverity.ERROR if z_overlap >= 25.0 else ValidationSeverity.WARNING
                add_issue(
                    sev,
                    d1,
                    "CLASH-MEPC-001",
                    f"Ceiling clash between {d1.value.upper()} '{id1}' ({s1}, {z1b:.0f}-{z1t:.0f} mm) and {d2.value.upper()} '{id2}' ({s2}, {z2b:.0f}-{z2t:.0f} mm).",
                    element_id=f"{id1} x {id2}",
                    location=Point2D(x=round(rep.x, 3), y=round(rep.y, 3)),
                    measured=f"{z_overlap:.0f} mm vertical overlap",
                    limit="0 mm overlap",
                )

    summary_by_rule: dict[str, int] = {}
    for iss in issues:
        summary_by_rule[iss.rule_code] = summary_by_rule.get(iss.rule_code, 0) + 1

    error_count = sum(1 for i in issues if i.severity == ValidationSeverity.ERROR)
    warning_count = sum(1 for i in issues if i.severity == ValidationSeverity.WARNING)
    info_count = sum(1 for i in issues if i.severity == ValidationSeverity.INFO)

    return ValidationReport(
        source_file=spatial.source_file,
        total_checks_run=checks_run,
        passed=(error_count == 0),
        error_count=error_count,
        warning_count=warning_count,
        info_count=info_count,
        issues=issues,
        summary_by_rule=summary_by_rule,
    )
