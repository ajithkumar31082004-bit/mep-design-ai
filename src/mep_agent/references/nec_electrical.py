"""Hardcoded deterministic Electrical engineering tables and Solar PV rules.

Sources:
- NEC 2023 Table 310.16 (Allowable Ampacities of Insulated Copper Conductors, 75°C)
- NEC 2023 Article 210 / 215 (Continuous load 125% factor => max 80% steady breaker loading)
- NEC 2023 Article 392 (Cable Tray fill factor <= 40%)
- NBC India 2016 Part 8 Sec 2 / ECBC 2017 (Power densities, demand factors, solar PV)
"""

from __future__ import annotations

from dataclasses import dataclass
from mep_agent.models import RoomType


# System parameters (Indian 415V 3-phase / 230V 1-phase, 50 Hz)
THREE_PHASE_VOLTAGE_V: int = 415
SINGLE_PHASE_VOLTAGE_V: int = 230
DEFAULT_POWER_FACTOR: float = 0.85
MAX_CONTINUOUS_BREAKER_LOAD_PCT: float = 80.0   # NEC 210.20(A)
MAX_VOLTAGE_DROP_PCT: float = 3.0               # NEC 210.19 FPN No. 4 (branch <= 3%)
COPPER_RESISTIVITY_OHM_MM2_M: float = 0.0225    # Copper at 75°C operating temp
ASSUMED_DEFAULT_RUN_M: float = 25.0

# Solar PV rules (terrace coordination)
TERRACE_EXCLUSION_FRACTION: float = 1.0 / 3.0   # Mandatory 1/3 terrace exclusion
SOLAR_PANEL_WIDTH_M: float = 1.13
SOLAR_PANEL_LENGTH_M: float = 2.28
SOLAR_PANEL_WP: float = 550.0                   # Standard mono-PERC 550 Wp module
SOLAR_ROW_PITCH_MARGIN_M: float = 0.45          # Maintenance walkway / shading clearance

# Standard MCB / MCCB ratings (A)
STANDARD_BREAKERS_A: tuple[int, ...] = (
    6, 10, 16, 20, 25, 32, 40, 50, 63, 80, 100, 125, 160, 200, 250, 320, 400, 630, 800,
)

# NEC Table 310.16 (75°C Copper) mapped to standard metric cable sizes (mm2)
# Tuple: (size_mm2, awg_equiv, ampacity_a)
NEC_CU_AMPACITY_TABLE: tuple[tuple[str, str, float], ...] = (
    ("1.5", "16 AWG", 15.0),
    ("2.5", "14 AWG", 20.0),
    ("4.0", "12 AWG", 25.0),
    ("6.0", "10 AWG", 35.0),
    ("10", "8 AWG", 50.0),
    ("16", "6 AWG", 65.0),
    ("25", "4 AWG", 85.0),
    ("35", "2 AWG", 115.0),
    ("50", "1/0 AWG", 150.0),
    ("70", "2/0 AWG", 175.0),
    ("95", "3/0 AWG", 200.0),
    ("120", "4/0 AWG", 230.0),
    ("150", "300 kcmil", 285.0),
    ("185", "350 kcmil", 310.0),
    ("240", "500 kcmil", 380.0),
    ("300", "600 kcmil", 420.0),
    ("400", "750 kcmil", 475.0),
)

# Standard perforated/ladder cable tray widths (mm)
CABLE_TRAY_WIDTHS_MM: tuple[int, ...] = (150, 300, 450, 600, 750, 900)
CABLE_TRAY_MAX_FILL_PCT: float = 40.0


@dataclass(frozen=True)
class ElectricalLoadProfile:
    lighting_w_m2: float
    small_power_w_m2: float
    demand_factor: float
    power_factor: float
    three_phase: bool
    reference: str


ELECTRICAL_LOAD_PROFILES: dict[RoomType, ElectricalLoadProfile] = {
    RoomType.OFFICE: ElectricalLoadProfile(10.0, 25.0, 0.80, 0.88, False, "ECBC 2017 / NEC 220.12 (Office)"),
    RoomType.DOUBLE_HEIGHT_LOBBY: ElectricalLoadProfile(14.0, 10.0, 0.85, 0.90, True, "ECBC 2017 / NBC 2016 (Lobby)"),
    RoomType.LOBBY: ElectricalLoadProfile(12.0, 10.0, 0.85, 0.90, False, "ECBC 2017 (Lobby)"),
    RoomType.CONFERENCE: ElectricalLoadProfile(12.0, 20.0, 0.75, 0.88, False, "ECBC 2017 (Conference)"),
    RoomType.CORRIDOR: ElectricalLoadProfile(6.0, 4.0, 0.90, 0.90, False, "ECBC 2017 (Corridor)"),
    RoomType.RETAIL: ElectricalLoadProfile(15.0, 30.0, 0.85, 0.85, True, "ECBC 2017 / NEC 220 (Retail)"),
    RoomType.SERVER_ROOM: ElectricalLoadProfile(8.0, 220.0, 0.95, 0.92, True, "NEC 2023 / Tier IT Room"),
    RoomType.PANTRY: ElectricalLoadProfile(10.0, 45.0, 0.70, 0.85, False, "NEC 2023 (Pantry/Break)"),
    RoomType.STAIRCASE: ElectricalLoadProfile(5.0, 2.0, 1.00, 0.90, False, "NBC 2016 (Emergency Lighting)"),
    RoomType.LIFT_CORE: ElectricalLoadProfile(6.0, 150.0, 0.80, 0.85, True, "NBC 2016 (Lift Feeder Estimate)"),
    RoomType.BASEMENT: ElectricalLoadProfile(4.0, 3.0, 0.90, 0.85, True, "NBC 2016 (Basement Lighting)"),
    RoomType.EV_CHARGING: ElectricalLoadProfile(5.0, 110.0, 1.00, 0.95, True, "NEC 625.41 (EV Continuous 125%)"),
    RoomType.PUMP_ROOM: ElectricalLoadProfile(6.0, 90.0, 0.85, 0.82, True, "NEC 430 / NBC 2016 (Pump Motors)"),
    RoomType.STP: ElectricalLoadProfile(6.0, 80.0, 0.85, 0.82, True, "NEC 430 / NBC 2016 (STP Blowers/Pumps)"),
    RoomType.AHU_ROOM: ElectricalLoadProfile(6.0, 35.0, 0.90, 0.85, True, "NEC 440 (AHU Plant Power)"),
    RoomType.ELECTRICAL_ROOM: ElectricalLoadProfile(8.0, 10.0, 1.00, 0.90, False, "NBC 2016 (Substation/Panel Room)"),
    RoomType.DG_ROOM: ElectricalLoadProfile(8.0, 15.0, 1.00, 0.85, True, "NBC 2016 (DG Auxiliaries)"),
    RoomType.TOILET: ElectricalLoadProfile(8.0, 10.0, 0.70, 0.85, False, "ECBC 2017 (Restroom)"),
    RoomType.REFUGE_FLOOR: ElectricalLoadProfile(4.0, 2.0, 1.00, 0.90, False, "NBC 2016 Part 4 (Refuge Lighting)"),
    RoomType.PLUMBING_SHAFT: ElectricalLoadProfile(0.0, 0.0, 0.0, 1.0, False, "Unpowered Service Shaft"),
    RoomType.TERRACE: ElectricalLoadProfile(2.0, 2.0, 0.80, 0.90, False, "Exterior Terrace Lighting"),
    RoomType.GENERIC: ElectricalLoadProfile(10.0, 15.0, 0.80, 0.85, False, "ECBC 2017 (General Default)"),
}


def get_electrical_profile(room_type: RoomType) -> ElectricalLoadProfile:
    return ELECTRICAL_LOAD_PROFILES.get(room_type, ELECTRICAL_LOAD_PROFILES[RoomType.GENERIC])


def select_breaker_and_cable(current_a: float, continuous: bool = True) -> tuple[int, str, str, float]:
    """Select standard breaker and NEC Table 310.16 copper cable size.

    Returns (breaker_a, cable_mm2, awg_equiv, cable_ampacity_a).
    """
    required_a = current_a * (1.25 if continuous else 1.0)
    breaker_a = next((b for b in STANDARD_BREAKERS_A if b >= required_a), STANDARD_BREAKERS_A[-1])
    for size_mm2, awg, ampacity in NEC_CU_AMPACITY_TABLE:
        if ampacity >= breaker_a:
            return breaker_a, size_mm2, awg, ampacity
    size_mm2, awg, ampacity = NEC_CU_AMPACITY_TABLE[-1]
    return breaker_a, size_mm2, awg, ampacity


def estimate_voltage_drop_pct(
    current_a: float,
    run_length_m: float,
    cable_size_mm2: str,
    voltage_v: int,
    three_phase: bool,
) -> float:
    """Compute percentage voltage drop for copper conductor."""
    area_mm2 = float(cable_size_mm2)
    multiplier = (3.0 ** 0.5) if three_phase else 2.0
    vd_v = multiplier * current_a * (COPPER_RESISTIVITY_OHM_MM2_M * run_length_m / area_mm2)
    return round((vd_v / voltage_v) * 100.0, 2)


def select_cable_tray_width_mm(circuit_count: int, total_demand_kw: float) -> int:
    """Deterministic perforated/ladder cable tray width from circuit count & load."""
    # Assume avg ~320 mm2 outer area per feeder incl. insulation / 0.4 fill factor
    req_width = max(150.0, (circuit_count * 26.0) + (total_demand_kw * 0.6))
    for w in CABLE_TRAY_WIDTHS_MM:
        if w >= req_width:
            return w
    return CABLE_TRAY_WIDTHS_MM[-1]


# Lumen-method lighting design tables (NBC 2016 Part 8 Sec 1 / ECBC 2017 / IS 3646)
@dataclass(frozen=True)
class LightingLuxProfile:
    target_lux: float
    luminaire_block: str
    luminaire_label: str
    luminaire_watts: float
    luminaire_lumens: float
    utilization_factor: float
    maintenance_factor: float
    reference: str


LIGHTING_LUX_PROFILES: dict[RoomType, LightingLuxProfile] = {
    RoomType.OFFICE: LightingLuxProfile(300.0, "LIGHT_FIXTURE_600", "LED 600x600 36W", 36.0, 4000.0, 0.65, 0.80, "IS 3646 / ECBC 2017 (Office 300 lux)"),
    RoomType.CONFERENCE: LightingLuxProfile(400.0, "LIGHT_FIXTURE_600", "LED 600x600 36W", 36.0, 4000.0, 0.65, 0.80, "IS 3646 / ECBC 2017 (Conference 400 lux)"),
    RoomType.DOUBLE_HEIGHT_LOBBY: LightingLuxProfile(200.0, "LIGHT_DOWNLIGHT", "LED High-Output DL 24W", 24.0, 2600.0, 0.50, 0.78, "IS 3646 / NBC 2016 (Double-Height Lobby 200 lux)"),
    RoomType.LOBBY: LightingLuxProfile(200.0, "LIGHT_DOWNLIGHT", "LED Downlight 15W", 15.0, 1600.0, 0.60, 0.80, "IS 3646 / ECBC 2017 (Lobby 200 lux)"),
    RoomType.CORRIDOR: LightingLuxProfile(100.0, "LIGHT_DOWNLIGHT", "LED Downlight 15W", 15.0, 1600.0, 0.58, 0.80, "IS 3646 / NBC 2016 (Corridor 100 lux)"),
    RoomType.RETAIL: LightingLuxProfile(350.0, "LIGHT_FIXTURE_600", "LED 600x600 36W", 36.0, 4000.0, 0.65, 0.80, "IS 3646 / ECBC 2017 (Retail 350 lux)"),
    RoomType.SERVER_ROOM: LightingLuxProfile(500.0, "LIGHT_INDUSTRIAL", "LED Linear Batten 40W", 40.0, 4800.0, 0.62, 0.80, "IS 3646 / ASHRAE TC 9.9 (IT Room 500 lux)"),
    RoomType.PANTRY: LightingLuxProfile(200.0, "LIGHT_DOWNLIGHT", "LED Downlight 15W", 15.0, 1600.0, 0.60, 0.78, "IS 3646 (Pantry 200 lux)"),
    RoomType.STAIRCASE: LightingLuxProfile(100.0, "LIGHT_INDUSTRIAL", "LED Bulkhead/Batten 20W", 20.0, 2200.0, 0.55, 0.80, "NBC 2016 Part 4 (Staircase 100 lux)"),
    RoomType.LIFT_CORE: LightingLuxProfile(150.0, "LIGHT_DOWNLIGHT", "LED Downlight 15W", 15.0, 1600.0, 0.55, 0.80, "NBC 2016 (Lift Lobby/Core 150 lux)"),
    RoomType.BASEMENT: LightingLuxProfile(75.0, "LIGHT_INDUSTRIAL", "LED WP Batten 40W", 40.0, 4800.0, 0.58, 0.72, "IS 3646 / NBC 2016 (Parking 75 lux)"),
    RoomType.EV_CHARGING: LightingLuxProfile(150.0, "LIGHT_INDUSTRIAL", "LED WP Batten 40W", 40.0, 4800.0, 0.58, 0.75, "IS 3646 / NBC 2016 (EV Bay 150 lux)"),
    RoomType.PUMP_ROOM: LightingLuxProfile(150.0, "LIGHT_INDUSTRIAL", "LED WP Batten 40W", 40.0, 4800.0, 0.55, 0.75, "IS 3646 (Pump Room 150 lux)"),
    RoomType.STP: LightingLuxProfile(150.0, "LIGHT_INDUSTRIAL", "LED WP Batten 40W", 40.0, 4800.0, 0.55, 0.72, "IS 3646 (STP Room 150 lux)"),
    RoomType.AHU_ROOM: LightingLuxProfile(150.0, "LIGHT_INDUSTRIAL", "LED Linear Batten 40W", 40.0, 4800.0, 0.55, 0.78, "IS 3646 (AHU Plant 150 lux)"),
    RoomType.ELECTRICAL_ROOM: LightingLuxProfile(200.0, "LIGHT_INDUSTRIAL", "LED Linear Batten 40W", 40.0, 4800.0, 0.60, 0.80, "IS 3646 (Electrical Room 200 lux)"),
    RoomType.DG_ROOM: LightingLuxProfile(150.0, "LIGHT_INDUSTRIAL", "LED WP Batten 40W", 40.0, 4800.0, 0.55, 0.72, "IS 3646 (DG Room 150 lux)"),
    RoomType.TOILET: LightingLuxProfile(150.0, "LIGHT_DOWNLIGHT", "LED IP44 Downlight 15W", 15.0, 1600.0, 0.55, 0.78, "IS 3646 (Toilet 150 lux)"),
    RoomType.REFUGE_FLOOR: LightingLuxProfile(100.0, "LIGHT_INDUSTRIAL", "LED Emergency Batten 20W", 20.0, 2200.0, 0.55, 0.80, "NBC 2016 Part 4 (Refuge Area 100 lux)"),
    RoomType.TERRACE: LightingLuxProfile(30.0, "LIGHT_INDUSTRIAL", "LED Exterior IP65 20W", 20.0, 2200.0, 0.45, 0.75, "IS 3646 (Terrace 30 lux)"),
    RoomType.GENERIC: LightingLuxProfile(250.0, "LIGHT_FIXTURE_600", "LED 600x600 36W", 36.0, 4000.0, 0.62, 0.80, "IS 3646 / ECBC 2017 (General 250 lux)"),
}


def get_lighting_profile(room_type: RoomType) -> LightingLuxProfile | None:
    if room_type == RoomType.PLUMBING_SHAFT:
        return None
    return LIGHTING_LUX_PROFILES.get(room_type, LIGHTING_LUX_PROFILES[RoomType.GENERIC])


def calculate_lumen_fixtures(area_m2: float, profile: LightingLuxProfile) -> tuple[int, float, float]:
    """Lumen method: N = ceil((E * A) / (lm * UF * MF)).

    Returns (fixture_count, achieved_lux, total_lighting_watts).
    """
    import math
    eff_lm = max(1.0, profile.luminaire_lumens * profile.utilization_factor * profile.maintenance_factor)
    count = max(1, math.ceil((profile.target_lux * max(area_m2, 1.0)) / eff_lm))
    achieved_lux = round((count * eff_lm) / max(area_m2, 1.0), 1)
    total_w = round(count * profile.luminaire_watts, 1)
    return count, achieved_lux, total_w

