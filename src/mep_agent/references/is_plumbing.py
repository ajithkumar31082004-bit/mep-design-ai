"""Hardcoded deterministic Plumbing & Local Exhaust reference tables.

Sources:
- IS 1172:1993 (Code of Basic Requirements for Water Supply, Drainage and Sanitation)
- IS 2065:1983 (Code of Practice for Water Supply in Buildings)
- IS 1742:1983 (Code of Practice for Building Drainage)
- NBC India 2016 Part 9 (Plumbing Services) & Part 8 (Local Exhaust for STP/EV/Pump Rooms)
"""

from __future__ import annotations

from dataclasses import dataclass
from mep_agent.models import RoomType


# Velocity limits for water supply pipes (m/s) - IS 2065 / NBC 2016
WATER_PIPE_MAX_VELOCITY_MS: float = 2.0
WATER_PIPE_DESIGN_VELOCITY_MS: float = 1.5

# Standard CPVC / UPVC nominal bores (DN mm, internal diameter mm, max L/s at 1.5-2.0 m/s)
WATER_PIPE_SIZING_TABLE: tuple[tuple[int, float, float], ...] = (
    (20, 16.0, 0.30),
    (25, 20.4, 0.55),
    (32, 26.2, 0.95),
    (40, 32.6, 1.50),
    (50, 40.8, 2.40),
    (65, 53.0, 4.10),
    (80, 66.0, 6.50),
    (100, 82.0, 10.20),
    (150, 125.0, 23.50),
)

# Soil / waste drainage pipe table (DN mm, min slope, max DFU) - IS 1742 / NBC 2016
DRAINAGE_PIPE_SIZING_TABLE: tuple[tuple[int, str, int], ...] = (
    (50, "1:40", 6),
    (75, "1:40", 16),
    (100, "1:60", 160),
    (150, "1:100", 620),
    (200, "1:150", 1400),
)

# Domestic water demand (LPCD - litres per capita per day) - IS 1172:1993
OFFICE_LPCD: float = 45.0
RESIDENTIAL_LPCD: float = 135.0
PEAK_FACTOR: float = 2.5


@dataclass(frozen=True)
class LocalExhaustRequirement:
    room_type: RoomType
    required_ach: float
    mandatory: bool
    service_label: str
    reference: str


MANDATORY_LOCAL_EXHAUSTS: dict[RoomType, LocalExhaustRequirement] = {
    RoomType.STP: LocalExhaustRequirement(
        room_type=RoomType.STP,
        required_ach=12.0,
        mandatory=True,
        service_label="STP Odour/Foul Exhaust",
        reference="NBC 2016 Part 8 / IS 2065 (STP 12 ACH Exhaust)",
    ),
    RoomType.EV_CHARGING: LocalExhaustRequirement(
        room_type=RoomType.EV_CHARGING,
        required_ach=8.0,
        mandatory=True,
        service_label="EV Charging Bay Smoke/Thermal Exhaust",
        reference="NBC 2016 / ASHRAE (EV Bay 8 ACH Normal / 12 ACH Fire)",
    ),
    RoomType.PUMP_ROOM: LocalExhaustRequirement(
        room_type=RoomType.PUMP_ROOM,
        required_ach=10.0,
        mandatory=True,
        service_label="Pump Room Heat/Moisture Exhaust",
        reference="NBC 2016 Part 8 (Pump Room 10 ACH Exhaust)",
    ),
    RoomType.TOILET: LocalExhaustRequirement(
        room_type=RoomType.TOILET,
        required_ach=10.0,
        mandatory=True,
        service_label="Toilet Mechanical Exhaust",
        reference="IS 1172 / NBC 2016 / ASHRAE 62.1 (10 ACH Exhaust)",
    ),
    RoomType.DG_ROOM: LocalExhaustRequirement(
        room_type=RoomType.DG_ROOM,
        required_ach=15.0,
        mandatory=True,
        service_label="DG Room Fume/Heat Exhaust",
        reference="NBC 2016 / CPCB (DG Room 15 ACH Exhaust)",
    ),
}


def size_water_pipe_dn(flow_lps: float) -> tuple[int, float]:
    """Return (DN_mm, velocity_ms) from IS 2065 water supply sizing table."""
    import math
    for dn, id_mm, max_lps in WATER_PIPE_SIZING_TABLE:
        if flow_lps <= max_lps:
            area_m2 = math.pi * ((id_mm / 1000.0) ** 2) / 4.0
            vel = (flow_lps / 1000.0) / area_m2
            return dn, round(vel, 2)
    dn, id_mm, _ = WATER_PIPE_SIZING_TABLE[-1]
    area_m2 = math.pi * ((id_mm / 1000.0) ** 2) / 4.0
    return dn, round((flow_lps / 1000.0) / area_m2, 2)


def size_drainage_pipe_dn(dfu: int) -> tuple[int, str]:
    """Return (DN_mm, min_slope) from IS 1742 / NBC 2016 drainage table."""
    for dn, slope, max_dfu in DRAINAGE_PIPE_SIZING_TABLE:
        if dfu <= max_dfu:
            return dn, slope
    dn, slope, _ = DRAINAGE_PIPE_SIZING_TABLE[-1]
    return dn, slope


# Fixture Unit (WSFU & DFU) table - NBC 2016 Part 9 / IS 2065 / IS 1742
@dataclass(frozen=True)
class FixtureUnitSpec:
    code: str
    block_name: str
    wsfu_cold: float
    wsfu_hot: float
    wsfu_flushing: float
    dfu: int
    reference: str


FIXTURE_UNITS: dict[str, FixtureUnitSpec] = {
    "WC": FixtureUnitSpec("WC", "WC_FIXTURE", 0.0, 0.0, 3.0, 4, "NBC 2016 Part 9 Table 2 (WC)"),
    "WHB": FixtureUnitSpec("WHB", "WASH_BASIN", 0.75, 0.75, 0.0, 2, "NBC 2016 Part 9 Table 2 (Wash Basin)"),
    "SINK": FixtureUnitSpec("SINK", "WASH_BASIN", 1.5, 1.5, 0.0, 3, "NBC 2016 Part 9 Table 2 (Pantry Sink)"),
    "FT": FixtureUnitSpec("FT", "FLOOR_TRAP", 0.0, 0.0, 0.0, 2, "IS 1742:1983 (Floor Trap)"),
    "HOSE": FixtureUnitSpec("HOSE", "FLOOR_TRAP", 2.5, 0.0, 0.0, 2, "IS 2065 (Hose/Service Bib)"),
}

# Rainwater down-take pipe sizing (max terrace catchment area m2 -> DN mm, min slope) - IS 1742
RAINWATER_PIPE_TABLE: tuple[tuple[float, int, str], ...] = (
    (45.0, 75, "1:60"),
    (120.0, 100, "1:75"),
    (320.0, 150, "1:100"),
    (750.0, 200, "1:120"),
)


def wsfu_to_lps(total_wsfu: float) -> float:
    """Deterministic Hunter curve approximation (metric L/s) for commercial buildings."""
    if total_wsfu <= 0:
        return 0.0
    return round(0.18 * (total_wsfu ** 0.62), 2)


def size_rainwater_pipe_dn(roof_area_m2: float) -> tuple[int, str]:
    """Size rainwater pipe (DN mm, slope) for 100 mm/hr design rainfall intensity (IS 1742)."""
    for max_area, dn, slope in RAINWATER_PIPE_TABLE:
        if roof_area_m2 <= max_area:
            return dn, slope
    _, dn, slope = RAINWATER_PIPE_TABLE[-1]
    return dn, slope

