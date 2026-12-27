"""Deterministic MEP scope classification and routing."""

from __future__ import annotations

from mep_agent.models import Discipline, RoomType, RoutingDecision, SpatialModel


def classify_scope(
    spatial: SpatialModel,
    requested: list[Discipline] | None = None,
) -> RoutingDecision:
    """Automatically classify engineering scope and route to required MEP disciplines.

    If `requested` is explicitly supplied, only those disciplines are run while still
    recording the detected spatial features and engineering rationale.
    """
    features: dict[str, int] = {
        "rooms": len(spatial.rooms),
        "double_height_lobbies": len(spatial.double_height_lobbies),
        "staircases": len(spatial.staircases),
        "lift_cores": len(spatial.lift_cores),
        "plumbing_shafts": len(spatial.plumbing_shafts),
        "refuge_floors": len(spatial.refuge_floors),
        "basements": len(spatial.rooms_of_type(RoomType.BASEMENT)),
        "stp_rooms": len(spatial.rooms_of_type(RoomType.STP)),
        "ev_charging_bays": len(spatial.rooms_of_type(RoomType.EV_CHARGING)),
        "pump_rooms": len(spatial.rooms_of_type(RoomType.PUMP_ROOM)),
        "toilets": len(spatial.rooms_of_type(RoomType.TOILET)),
        "terraces": len(spatial.rooms_of_type(RoomType.TERRACE)),
        "columns": len(spatial.columns),
    }

    reasons: dict[str, list[str]] = {}
    auto_selected: list[Discipline] = []

    # HVAC routing triggers
    hvac_reasons: list[str] = []
    conditioned = spatial.rooms_of_type(
        RoomType.OFFICE, RoomType.LOBBY, RoomType.DOUBLE_HEIGHT_LOBBY,
        RoomType.CONFERENCE, RoomType.RETAIL, RoomType.SERVER_ROOM,
        RoomType.PANTRY, RoomType.CORRIDOR, RoomType.GENERIC,
    )
    if conditioned:
        hvac_reasons.append(f"{len(conditioned)} conditioned space(s) require cooling load (TR/CFM) & ducting")
    if features["double_height_lobbies"]:
        hvac_reasons.append("Double-height lobby detected: stratified/high-level relief strategy")
    if features["staircases"]:
        hvac_reasons.append("Staircase detected: 50 Pa pressurization per NBC 2016 / BS EN 12101-6")
    if features["basements"]:
        hvac_reasons.append("Basement detected: jet-fan ventilation (6 ACH normal / 12 ACH fire)")
    if hvac_reasons:
        auto_selected.append(Discipline.HVAC)
        reasons[Discipline.HVAC.value] = hvac_reasons

    # Fire & Safety routing triggers
    fire_reasons: list[str] = []
    if spatial.rooms:
        fire_reasons.append("IS 2189 detector spacing, IS 15105 sprinkler hazard layout, MCP <= 30 m")
        fire_reasons.append("IS 2190 extinguisher distribution & NBC 2016 exit signage")
    if features["refuge_floors"]:
        fire_reasons.append("Refuge floor detected: dedicated life-safety signage & alarm coverage")
    if fire_reasons:
        auto_selected.append(Discipline.FIRE)
        reasons[Discipline.FIRE.value] = fire_reasons

    # Electrical routing triggers
    elec_reasons: list[str] = []
    if spatial.rooms:
        elec_reasons.append("Load calculation, 3-phase panel schedules, NEC 310.16 cable sizing & tray routing")
    if features["terraces"]:
        elec_reasons.append("Terrace detected: solar PV coordination with 1/3 terrace exclusion rule")
    if elec_reasons:
        auto_selected.append(Discipline.ELECTRICAL)
        reasons[Discipline.ELECTRICAL.value] = elec_reasons

    # Plumbing & Local Exhaust routing triggers
    plumb_reasons: list[str] = []
    if features["plumbing_shafts"] or features["toilets"] or features["pump_rooms"] or features["stp_rooms"] or features["ev_charging_bays"]:
        plumb_reasons.append("IS 1172 / IS 2065 pipe sizing & shaft/riser routing")
    if features["stp_rooms"] or features["ev_charging_bays"] or features["pump_rooms"] or features["toilets"]:
        plumb_reasons.append("Mandatory local exhaust extraction for STP / EV / pump / toilet rooms")
    if plumb_reasons:
        auto_selected.append(Discipline.PLUMBING)
        reasons[Discipline.PLUMBING.value] = plumb_reasons

    final = requested if requested else auto_selected
    return RoutingDecision(
        selected_disciplines=final,
        reasons=reasons,
        detected_features=features,
    )
