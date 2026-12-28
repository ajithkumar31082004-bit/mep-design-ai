"""Hardcoded deterministic HVAC engineering tables and formulas.

Sources:
- ASHRAE Handbook - Fundamentals (Equal-friction duct sizing, Huebscher equation)
- ASHRAE Standard 62.1-2022 (Ventilation & fresh air rates)
- NBC India 2016 Part 8 Sec 3 (Air Conditioning, Heating & Mechanical Ventilation)
- NBC India 2016 Part 4 (Basement ventilation: 6 ACH normal / 12 ACH fire, staircase pressurization)
- BS EN 12101-6 (Pressurization differential pressure 50 Pa & 0.75-1.0 m/s door velocity)
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from mep_agent.models import RoomType


@dataclass(frozen=True)
class CoolingLoadProfile:
    room_type: RoomType
    conditioned: bool
    watts_per_m2: float          # Total cooling load density (W/m2)
    sensible_heat_ratio: float   # SHR
    occupant_density_m2_per_p: float
    oa_cfm_per_person: float     # ASHRAE 62.1 Rp
    oa_cfm_per_m2: float         # ASHRAE 62.1 Ra (converted from cfm/ft2 * 10.7639)
    design_ach_normal: float
    design_ach_fire: float | None
    supply_delta_t_f: float      # Supply-to-room delta T (deg F) for CFM = Q_sens / (1.08 * dT)
    reference: str


# 1 TR = 3516.85 W = 12,000 BTU/hr
WATTS_PER_TR: float = 3516.85
BTU_HR_PER_TR: float = 12000.0
W_TO_BTU_HR: float = 3.41214
M3S_TO_CFM: float = 2118.88
M_TO_FT: float = 3.28084
M2_TO_FT2: float = 10.76391

# Velocity & friction limits (m/s, Pa/m)
MAX_MAIN_DUCT_VELOCITY_MS: float = 7.0
MAX_BRANCH_DUCT_VELOCITY_MS: float = 5.0
MAX_RUNOUT_DUCT_VELOCITY_MS: float = 2.5
DESIGN_FRICTION_RATE_PA_M: float = 0.85   # ~0.10 in.wg / 100 ft
MAX_ASPECT_RATIO: float = 4.0
DEFAULT_OLYMPIA_MAX_DUCT_DEPTH_MM: int = 400

# Clearances for Ceiling Void Compliance (mm)
DUCT_INSULATION_THICKNESS_MM: dict[str, int] = {
    "supply": 19,          # Closed-cell elastomeric / nitrile rubber per ECBC/ASHRAE
    "return": 13,
    "tfa": 19,
    "exhaust": 0,
    "pressurization": 0,
}
HANGER_CLEARANCE_MM: int = 50  # Threaded rod + clevis / trapeze angle + spring margin

# Standard fabricated GI rectangular duct dimensions (mm), 50 mm / 100 mm increments
STANDARD_DUCT_HEIGHTS_MM: tuple[int, ...] = (
    150, 200, 250, 300, 350, 400, 450, 500, 550, 600, 700, 800, 900, 1000,
)
STANDARD_DUCT_WIDTHS_MM: tuple[int, ...] = (
    150, 200, 250, 300, 350, 400, 450, 500, 550, 600, 650, 700, 750, 800,
    900, 1000, 1100, 1200, 1300, 1400, 1500, 1600, 1750, 1800, 2000, 2200, 2400, 2600,
)

# Standard ceiling supply diffuser capacity table (size_mm, max_cfm, throw_m)
DIFFUSER_TABLE: tuple[tuple[str, float, float], ...] = (
    ("300x300", 250.0, 2.2),
    ("450x450", 450.0, 3.0),
    ("600x600", 750.0, 3.8),
)

# Standard induction jet fan catalog for basement ventilation
JET_FAN_UNIT_THRUST_N: float = 50.0
JET_FAN_AREA_COVERAGE_M2: float = 350.0
JET_FAN_AIRFLOW_CMH: float = 5400.0
JET_FAN_POWER_KW: float = 1.5
JET_FAN_SPACING_M: float = 18.0

# Staircase pressurization defaults (NBC 2016 Part 4 / BS EN 12101-6)
STAIRCASE_PRESSURIZATION_DELTA_PA: float = 50.0
STAIRCASE_MIN_DOOR_VELOCITY_MS: float = 0.75
STAIRCASE_OPEN_DOOR_AREA_M2: float = 2.0  # 1.0 m x 2.0 m single-leaf fire door
STAIRCASE_LEAKAGE_SAFETY_FACTOR: float = 1.25

# Double-height lobby stratification factor (cool occupied zone up to 3.0m, high-level return/relief)
DOUBLE_HEIGHT_OCCUPIED_ZONE_M: float = 3.0
DOUBLE_HEIGHT_PERIMETER_LOAD_MULTIPLIER: float = 1.25

# Mandatory mechanical ventilation ACH table (ASHRAE / NBC 2016 Part 8)
COOLING_LOAD_PROFILES: dict[RoomType, CoolingLoadProfile] = {
    RoomType.OFFICE: CoolingLoadProfile(
        room_type=RoomType.OFFICE, conditioned=True,
        watts_per_m2=185.0, sensible_heat_ratio=0.78, occupant_density_m2_per_p=9.3,
        oa_cfm_per_person=5.0, oa_cfm_per_m2=0.65, design_ach_normal=6.0, design_ach_fire=None,
        supply_delta_t_f=20.0, reference="ASHRAE 62.1-2022 / NBC 2016 Part 8 Sec 3"
    ),
    RoomType.DOUBLE_HEIGHT_LOBBY: CoolingLoadProfile(
        room_type=RoomType.DOUBLE_HEIGHT_LOBBY, conditioned=True,
        watts_per_m2=240.0, sensible_heat_ratio=0.75, occupant_density_m2_per_p=4.6,
        oa_cfm_per_person=5.0, oa_cfm_per_m2=0.65, design_ach_normal=6.0, design_ach_fire=10.0,
        supply_delta_t_f=20.0, reference="ASHRAE Applications Ch.4 (Atrium/Double-Height) / NBC 2016"
    ),
    RoomType.LOBBY: CoolingLoadProfile(
        room_type=RoomType.LOBBY, conditioned=True,
        watts_per_m2=200.0, sensible_heat_ratio=0.76, occupant_density_m2_per_p=5.0,
        oa_cfm_per_person=5.0, oa_cfm_per_m2=0.65, design_ach_normal=6.0, design_ach_fire=None,
        supply_delta_t_f=20.0, reference="ASHRAE 62.1-2022 / NBC 2016 Part 8"
    ),
    RoomType.CONFERENCE: CoolingLoadProfile(
        room_type=RoomType.CONFERENCE, conditioned=True,
        watts_per_m2=250.0, sensible_heat_ratio=0.72, occupant_density_m2_per_p=2.0,
        oa_cfm_per_person=5.0, oa_cfm_per_m2=0.65, design_ach_normal=8.0, design_ach_fire=None,
        supply_delta_t_f=18.0, reference="ASHRAE 62.1-2022 (Conference/Meeting)"
    ),
    RoomType.CORRIDOR: CoolingLoadProfile(
        room_type=RoomType.CORRIDOR, conditioned=True,
        watts_per_m2=110.0, sensible_heat_ratio=0.82, occupant_density_m2_per_p=18.6,
        oa_cfm_per_person=0.0, oa_cfm_per_m2=0.65, design_ach_normal=4.0, design_ach_fire=None,
        supply_delta_t_f=20.0, reference="ASHRAE 62.1-2022 (Corridors)"
    ),
    RoomType.RETAIL: CoolingLoadProfile(
        room_type=RoomType.RETAIL, conditioned=True,
        watts_per_m2=230.0, sensible_heat_ratio=0.74, occupant_density_m2_per_p=6.0,
        oa_cfm_per_person=7.5, oa_cfm_per_m2=1.29, design_ach_normal=8.0, design_ach_fire=None,
        supply_delta_t_f=20.0, reference="ASHRAE 62.1-2022 (Sales/Retail)"
    ),
    RoomType.SERVER_ROOM: CoolingLoadProfile(
        room_type=RoomType.SERVER_ROOM, conditioned=True,
        watts_per_m2=650.0, sensible_heat_ratio=0.95, occupant_density_m2_per_p=30.0,
        oa_cfm_per_person=5.0, oa_cfm_per_m2=0.0, design_ach_normal=20.0, design_ach_fire=None,
        supply_delta_t_f=18.0, reference="ASHRAE TC 9.9 (IT Equipment Spaces)"
    ),
    RoomType.PANTRY: CoolingLoadProfile(
        room_type=RoomType.PANTRY, conditioned=True,
        watts_per_m2=210.0, sensible_heat_ratio=0.70, occupant_density_m2_per_p=9.3,
        oa_cfm_per_person=5.0, oa_cfm_per_m2=0.65, design_ach_normal=10.0, design_ach_fire=None,
        supply_delta_t_f=20.0, reference="ASHRAE 62.1-2022 (Break Room/Pantry)"
    ),
    RoomType.STAIRCASE: CoolingLoadProfile(
        room_type=RoomType.STAIRCASE, conditioned=False,
        watts_per_m2=0.0, sensible_heat_ratio=1.0, occupant_density_m2_per_p=10.0,
        oa_cfm_per_person=0.0, oa_cfm_per_m2=0.0, design_ach_normal=0.0, design_ach_fire=12.0,
        supply_delta_t_f=20.0, reference="NBC 2016 Part 4 / BS EN 12101-6 (Pressurization)"
    ),
    RoomType.LIFT_CORE: CoolingLoadProfile(
        room_type=RoomType.LIFT_CORE, conditioned=False,
        watts_per_m2=0.0, sensible_heat_ratio=1.0, occupant_density_m2_per_p=100.0,
        oa_cfm_per_person=0.0, oa_cfm_per_m2=0.0, design_ach_normal=4.0, design_ach_fire=12.0,
        supply_delta_t_f=20.0, reference="NBC 2016 Part 4 / Lift Lobby Pressurization"
    ),
    RoomType.BASEMENT: CoolingLoadProfile(
        room_type=RoomType.BASEMENT, conditioned=False,
        watts_per_m2=0.0, sensible_heat_ratio=1.0, occupant_density_m2_per_p=50.0,
        oa_cfm_per_person=0.0, oa_cfm_per_m2=0.0, design_ach_normal=6.0, design_ach_fire=12.0,
        supply_delta_t_f=20.0, reference="NBC 2016 Part 4 Cl. 4.6.2 (6 ACH Normal / 12 ACH Fire)"
    ),
    RoomType.STP: CoolingLoadProfile(
        room_type=RoomType.STP, conditioned=False,
        watts_per_m2=0.0, sensible_heat_ratio=1.0, occupant_density_m2_per_p=50.0,
        oa_cfm_per_person=0.0, oa_cfm_per_m2=0.0, design_ach_normal=12.0, design_ach_fire=12.0,
        supply_delta_t_f=20.0, reference="NBC 2016 Part 8 / ASHRAE (STP Odour Exhaust 12 ACH)"
    ),
    RoomType.EV_CHARGING: CoolingLoadProfile(
        room_type=RoomType.EV_CHARGING, conditioned=False,
        watts_per_m2=0.0, sensible_heat_ratio=1.0, occupant_density_m2_per_p=30.0,
        oa_cfm_per_person=0.0, oa_cfm_per_m2=0.0, design_ach_normal=8.0, design_ach_fire=12.0,
        supply_delta_t_f=20.0, reference="NBC 2016 / ASHRAE (EV Bay Exhaust 8 ACH / 12 ACH Fire)"
    ),
    RoomType.PUMP_ROOM: CoolingLoadProfile(
        room_type=RoomType.PUMP_ROOM, conditioned=False,
        watts_per_m2=0.0, sensible_heat_ratio=1.0, occupant_density_m2_per_p=50.0,
        oa_cfm_per_person=0.0, oa_cfm_per_m2=0.0, design_ach_normal=10.0, design_ach_fire=12.0,
        supply_delta_t_f=20.0, reference="NBC 2016 Part 8 (Pump Room Ventilation 10 ACH)"
    ),
    RoomType.TOILET: CoolingLoadProfile(
        room_type=RoomType.TOILET, conditioned=False,
        watts_per_m2=0.0, sensible_heat_ratio=1.0, occupant_density_m2_per_p=10.0,
        oa_cfm_per_person=0.0, oa_cfm_per_m2=0.0, design_ach_normal=10.0, design_ach_fire=None,
        supply_delta_t_f=20.0, reference="ASHRAE 62.1-2022 / NBC 2016 (Toilet Exhaust 10 ACH)"
    ),
    RoomType.DG_ROOM: CoolingLoadProfile(
        room_type=RoomType.DG_ROOM, conditioned=False,
        watts_per_m2=0.0, sensible_heat_ratio=1.0, occupant_density_m2_per_p=50.0,
        oa_cfm_per_person=0.0, oa_cfm_per_m2=0.0, design_ach_normal=15.0, design_ach_fire=None,
        supply_delta_t_f=20.0, reference="NBC 2016 / CPCB (DG Room Ventilation 15 ACH)"
    ),
    RoomType.ELECTRICAL_ROOM: CoolingLoadProfile(
        room_type=RoomType.ELECTRICAL_ROOM, conditioned=False,
        watts_per_m2=0.0, sensible_heat_ratio=1.0, occupant_density_m2_per_p=50.0,
        oa_cfm_per_person=0.0, oa_cfm_per_m2=0.0, design_ach_normal=6.0, design_ach_fire=None,
        supply_delta_t_f=20.0, reference="NBC 2016 Part 8 (Electrical Panel Room 6 ACH)"
    ),
    RoomType.AHU_ROOM: CoolingLoadProfile(
        room_type=RoomType.AHU_ROOM, conditioned=False,
        watts_per_m2=0.0, sensible_heat_ratio=1.0, occupant_density_m2_per_p=50.0,
        oa_cfm_per_person=0.0, oa_cfm_per_m2=0.0, design_ach_normal=4.0, design_ach_fire=None,
        supply_delta_t_f=20.0, reference="ASHRAE Handbook (Mechanical Plant Room)"
    ),
    RoomType.REFUGE_FLOOR: CoolingLoadProfile(
        room_type=RoomType.REFUGE_FLOOR, conditioned=False,
        watts_per_m2=0.0, sensible_heat_ratio=1.0, occupant_density_m2_per_p=0.5,
        oa_cfm_per_person=0.0, oa_cfm_per_m2=0.0, design_ach_normal=0.0, design_ach_fire=0.0,
        supply_delta_t_f=20.0, reference="NBC 2016 Part 4 (Naturally Ventilated Refuge Area)"
    ),
    RoomType.PLUMBING_SHAFT: CoolingLoadProfile(
        room_type=RoomType.PLUMBING_SHAFT, conditioned=False,
        watts_per_m2=0.0, sensible_heat_ratio=1.0, occupant_density_m2_per_p=100.0,
        oa_cfm_per_person=0.0, oa_cfm_per_m2=0.0, design_ach_normal=0.0, design_ach_fire=0.0,
        supply_delta_t_f=20.0, reference="NBC 2016 Part 9 (Service Shaft)"
    ),
    RoomType.TERRACE: CoolingLoadProfile(
        room_type=RoomType.TERRACE, conditioned=False,
        watts_per_m2=0.0, sensible_heat_ratio=1.0, occupant_density_m2_per_p=20.0,
        oa_cfm_per_person=0.0, oa_cfm_per_m2=0.0, design_ach_normal=0.0, design_ach_fire=0.0,
        supply_delta_t_f=20.0, reference="Exterior Open Terrace"
    ),
    RoomType.GENERIC: CoolingLoadProfile(
        room_type=RoomType.GENERIC, conditioned=True,
        watts_per_m2=170.0, sensible_heat_ratio=0.78, occupant_density_m2_per_p=10.0,
        oa_cfm_per_person=5.0, oa_cfm_per_m2=0.65, design_ach_normal=6.0, design_ach_fire=None,
        supply_delta_t_f=20.0, reference="ASHRAE 62.1-2022 (General Occupied Default)"
    ),
}


def get_cooling_profile(room_type: RoomType) -> CoolingLoadProfile:
    return COOLING_LOAD_PROFILES.get(room_type, COOLING_LOAD_PROFILES[RoomType.GENERIC])


def huebscher_equivalent_diameter_mm(width_mm: float, height_mm: float) -> float:
    """Huebscher equation: d_e = 1.30 * (a*b)^0.625 / (a+b)^0.25."""
    return 1.30 * ((width_mm * height_mm) ** 0.625) / ((width_mm + height_mm) ** 0.25)


def friction_loss_pa_per_m(velocity_ms: float, eq_diam_mm: float) -> float:
    """Darcy-Weisbach approximation for galvanized steel duct (rho=1.2 kg/m3, e=0.09 mm)."""
    if eq_diam_mm <= 0 or velocity_ms <= 0:
        return 0.0
    d_m = eq_diam_mm / 1000.0
    re = max(1000.0, velocity_ms * d_m / 1.5e-5)
    rel_rough = 0.00009 / d_m
    # Swamee-Jain explicit friction factor
    f = 0.25 / (math.log10(rel_rough / 3.7 + 5.74 / (re ** 0.9)) ** 2)
    return f * (1.2 * velocity_ms ** 2) / (2.0 * d_m)


def size_rectangular_duct(
    airflow_cfm: float,
    service: str,
    available_void_mm: float,
    is_main: bool = True,
    max_velocity_ms: float | None = None,
    max_duct_depth_mm: int | None = None,
) -> dict[str, int | float | bool | str]:
    """Deterministically size a rectangular GI duct respecting velocity and ceiling void.

    Enforces:
        duct_height_mm + 2 * insulation_mm + hanger_clearance_mm <= available_void_mm
    and optional consultancy depth cap (e.g., Olympia Guindy 400 mm max duct depth).
    """
    airflow_m3s = max(airflow_cfm, 1.0) / M3S_TO_CFM
    vel_limit = max_velocity_ms if max_velocity_ms is not None else (
        MAX_MAIN_DUCT_VELOCITY_MS if is_main else MAX_BRANCH_DUCT_VELOCITY_MS
    )
    insul_mm = DUCT_INSULATION_THICKNESS_MM.get(service, 0)
    void_max_h = available_void_mm - (2 * insul_mm + HANGER_CLEARANCE_MM)
    cap_h = min(void_max_h, float(max_duct_depth_mm)) if max_duct_depth_mm is not None else void_max_h

    # Required minimum cross-sectional area from velocity limit
    min_area_m2 = airflow_m3s / vel_limit

    candidates: list[tuple[float, int, int, float, float, float, bool]] = []
    for h in STANDARD_DUCT_HEIGHTS_MM:
        for w in STANDARD_DUCT_WIDTHS_MM:
            if w < h:
                continue
            ar = w / h
            if ar > MAX_ASPECT_RATIO:
                continue
            area_m2 = (w * h) / 1_000_000.0
            if area_m2 < min_area_m2:
                continue
            vel = airflow_m3s / area_m2
            d_e = huebscher_equivalent_diameter_mm(w, h)
            dp = friction_loss_pa_per_m(vel, d_e)
            void_ok = h <= void_max_h
            depth_ok = True if max_duct_depth_mm is None else (h <= max_duct_depth_mm)
            # Prefer void-compliant, then depth-cap-compliant, then coordinated <=300mm height for plenum clearance
            plenum_pen = 20.0 if (h > 300 and available_void_mm >= 450.0) else 0.0
            score = (
                (0.0 if void_ok else 1000.0)
                + (0.0 if depth_ok else 500.0)
                + plenum_pen
                + abs(dp - DESIGN_FRICTION_RATE_PA_M) * 10.0
                + (h / 1000.0) * 8.0
                + area_m2 * 2.0
            )
            candidates.append((score, w, h, vel, dp, ar, void_ok and (h <= cap_h or max_duct_depth_mm is None or void_ok)))

    if candidates:
        candidates.sort(key=lambda c: c[0])
        _, w, h, vel, dp, ar, _ = candidates[0]
        void_ok = h <= void_max_h
    else:
        # Fallback to largest standard duct if flow exceeds table
        w, h = STANDARD_DUCT_WIDTHS_MM[-1], STANDARD_DUCT_HEIGHTS_MM[-1]
        area_m2 = (w * h) / 1_000_000.0
        vel = airflow_m3s / area_m2
        dp = friction_loss_pa_per_m(vel, huebscher_equivalent_diameter_mm(w, h))
        ar = w / h
        void_ok = h <= void_max_h

    return {
        "width_mm": int(w),
        "height_mm": int(h),
        "insulation_mm": insul_mm,
        "hanger_clearance_mm": HANGER_CLEARANCE_MM,
        "velocity_ms": round(vel, 2),
        "friction_pa_m": round(dp, 3),
        "aspect_ratio": round(ar, 2),
        "void_compliant": bool(void_ok),
        "depth_cap_compliant": True if max_duct_depth_mm is None else bool(h <= max_duct_depth_mm),
        "required_void_mm": h + 2 * insul_mm + HANGER_CLEARANCE_MM,
        "tag": f"{w}x{h} / {int(round(airflow_cfm))} CFM",
    }


def select_diffuser(cfm_per_unit: float) -> tuple[str, float, float]:
    """Select the smallest standard ceiling diffuser that handles cfm_per_unit."""
    for size, max_cfm, throw_m in DIFFUSER_TABLE:
        if cfm_per_unit <= max_cfm:
            return size, max_cfm, throw_m
    return DIFFUSER_TABLE[-1]
