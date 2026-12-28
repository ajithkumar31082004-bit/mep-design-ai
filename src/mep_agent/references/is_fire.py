"""Hardcoded deterministic Fire & Safety engineering tables.

Sources:
- IS 2189:2008 (Selection, Installation and Maintenance of Automatic Fire Detection & Alarm System)
- IS 15105:2002 (Design and Installation of Fixed Automatic Sprinkler Fire Extinguishing Systems)
- NBC India 2016 Part 4 (Fire and Life Safety: MCP travel distance, extinguishers, exit signs)
"""

from __future__ import annotations

from dataclasses import dataclass
from mep_agent.models import RoomType


# IS 2189:2008 Cl. 10 - Point-type Detector Coverage Limits
SMOKE_DETECTOR_MAX_AREA_M2: float = 100.0      # Optical smoke detector (flat ceiling <= 4m)
SMOKE_DETECTOR_MAX_SPACING_M: float = 7.5      # Max distance to wall / half spacing
SMOKE_DETECTOR_CENTER_SPACING_M: float = 9.0   # Practical grid center-to-center <= 10.6 m (7.5 * sqrt(2))
SMOKE_DETECTOR_MAX_RADIUS_M: float = 7.5       # Max distance from any point to detector
HEAT_DETECTOR_MAX_AREA_M2: float = 50.0        # Heat detector (pantries, STP, DG, basements)
HEAT_DETECTOR_MAX_SPACING_M: float = 5.3
HEAT_DETECTOR_CENTER_SPACING_M: float = 7.0
DOUBLE_HEIGHT_BEAM_DETECTOR_THRESHOLD_M: float = 6.0  # Optical beam detector recommended > 6 m

# Manual Call Point (MCP) - IS 2189 / NBC 2016 Part 4
MCP_MAX_TRAVEL_DISTANCE_M: float = 30.0
MCP_MOUNTING_HEIGHT_M: float = 1.4

# Fire Extinguishers - IS 2190:2010 / NBC 2016 Part 4
EXTINGUISHER_MAX_TRAVEL_M: float = 15.0        # Class A/B/C max travel distance
EXTINGUISHER_AREA_PER_UNIT_M2: float = 200.0

# Emergency Exit Signage - NBC 2016 Part 4
EXIT_SIGN_MAX_VIEWING_DISTANCE_M: float = 25.0


@dataclass(frozen=True)
class SprinklerHazardSpec:
    hazard_class: str
    density_mm_min: float
    area_of_operation_m2: float
    max_area_per_head_m2: float
    max_spacing_m: float
    max_wall_distance_m: float
    k_factor_metric: float
    reference: str


SPRINKLER_HAZARDS: dict[str, SprinklerHazardSpec] = {
    "LH": SprinklerHazardSpec(
        hazard_class="Light Hazard (LH)",
        density_mm_min=2.25,
        area_of_operation_m2=84.0,
        max_area_per_head_m2=21.0,
        max_spacing_m=4.6,
        max_wall_distance_m=2.3,
        k_factor_metric=80.0,
        reference="IS 15105:2002 Table 1 & 2 (Light Hazard)",
    ),
    "OH1": SprinklerHazardSpec(
        hazard_class="Ordinary Hazard Group 1 (OH1)",
        density_mm_min=5.0,
        area_of_operation_m2=72.0,
        max_area_per_head_m2=12.0,
        max_spacing_m=4.0,
        max_wall_distance_m=2.0,
        k_factor_metric=80.0,
        reference="IS 15105:2002 Table 1 & 2 (Ordinary Hazard I)",
    ),
    "OH2": SprinklerHazardSpec(
        hazard_class="Ordinary Hazard Group 2 (OH2)",
        density_mm_min=5.0,
        area_of_operation_m2=144.0,
        max_area_per_head_m2=12.0,
        max_spacing_m=4.0,
        max_wall_distance_m=2.0,
        k_factor_metric=80.0,
        reference="IS 15105:2002 Table 1 & 2 (Ordinary Hazard II)",
    ),
    "OH3": SprinklerHazardSpec(
        hazard_class="Ordinary Hazard Group 3 (OH3)",
        density_mm_min=5.0,
        area_of_operation_m2=216.0,
        max_area_per_head_m2=12.0,
        max_spacing_m=4.0,
        max_wall_distance_m=2.0,
        k_factor_metric=80.0,
        reference="IS 15105:2002 Table 1 & 2 (Ordinary Hazard III)",
    ),
    "HH": SprinklerHazardSpec(
        hazard_class="High Hazard (HH)",
        density_mm_min=10.0,
        area_of_operation_m2=260.0,
        max_area_per_head_m2=9.0,
        max_spacing_m=3.7,
        max_wall_distance_m=1.85,
        k_factor_metric=115.0,
        reference="IS 15105:2002 Table 1 & 2 (High Hazard)",
    ),
}


def get_sprinkler_hazard(room_type: RoomType) -> SprinklerHazardSpec | None:
    """Map room occupancy to IS 15105 sprinkler hazard class (None where prohibited)."""
    if room_type in (
        RoomType.ELECTRICAL_ROOM,
        RoomType.SERVER_ROOM,
        RoomType.PLUMBING_SHAFT,
        RoomType.TERRACE,
        RoomType.LIFT_CORE,
        RoomType.DG_ROOM,
    ):
        return None  # Clean agent / gas suppression / dry shaft / exterior
    if room_type in (RoomType.OFFICE, RoomType.CONFERENCE, RoomType.LOBBY, RoomType.DOUBLE_HEIGHT_LOBBY, RoomType.CORRIDOR, RoomType.TOILET, RoomType.STAIRCASE, RoomType.REFUGE_FLOOR):
        return SPRINKLER_HAZARDS["LH"]
    if room_type in (RoomType.RETAIL, RoomType.PANTRY, RoomType.AHU_ROOM, RoomType.PUMP_ROOM):
        return SPRINKLER_HAZARDS["OH1"]
    if room_type in (RoomType.BASEMENT, RoomType.EV_CHARGING):
        return SPRINKLER_HAZARDS["OH2"]
    if room_type == RoomType.STP:
        return SPRINKLER_HAZARDS["OH1"]
    return SPRINKLER_HAZARDS["LH"]


def get_detector_type(room_type: RoomType, ceiling_height_m: float) -> tuple[str | None, float, float, str]:
    """Return (detector_kind, max_spacing_m, max_area_m2, code_ref) per IS 2189."""
    if room_type in (RoomType.TERRACE, RoomType.PLUMBING_SHAFT, RoomType.TOILET):
        return (None, 0.0, 0.0, "IS 2189:2008 (Exempt)")
    if ceiling_height_m >= DOUBLE_HEIGHT_BEAM_DETECTOR_THRESHOLD_M and room_type == RoomType.DOUBLE_HEIGHT_LOBBY:
        return ("BEAM_DETECTOR", 12.0, 144.0, "IS 2189:2008 Cl. 10.6 (Optical Beam > 6 m height)")
    if room_type in (RoomType.BASEMENT, RoomType.PANTRY, RoomType.DG_ROOM, RoomType.PUMP_ROOM, RoomType.STP, RoomType.EV_CHARGING):
        return ("HEAT_DETECTOR", HEAT_DETECTOR_CENTER_SPACING_M, HEAT_DETECTOR_MAX_AREA_M2, "IS 2189:2008 Table 1 (Heat Detector)")
    return ("SMOKE_DETECTOR", SMOKE_DETECTOR_CENTER_SPACING_M, SMOKE_DETECTOR_MAX_AREA_M2, "IS 2189:2008 Table 1 (Smoke Detector)")


def get_extinguisher_spec(room_type: RoomType) -> tuple[str, str]:
    """Return (extinguisher_type, rating) per IS 2190 / NBC 2016."""
    if room_type in (RoomType.ELECTRICAL_ROOM, RoomType.SERVER_ROOM):
        return ("CO2", "4.5 kg CO2 (Class B/C/E)")
    if room_type in (RoomType.DG_ROOM, RoomType.EV_CHARGING, RoomType.BASEMENT, RoomType.PUMP_ROOM):
        return ("ABC_DCP", "6 kg ABC Dry Powder")
    if room_type == RoomType.PANTRY:
        return ("CO2_FOAM", "4.5 kg CO2 / Mechanical Foam")
    return ("ABC_DCP", "6 kg ABC / 9 L Water Mist")


# IS 15105:2002 Table 15 (Light/Ordinary Hazard pipe sizing schedule by max heads served)
SPRINKLER_PIPE_SCHEDULE: tuple[tuple[int, int], ...] = (
    (2, 25),
    (5, 32),
    (10, 40),
    (30, 50),
    (60, 65),
    (100, 80),
    (200, 100),
)


def size_sprinkler_pipe_dn(head_count: int) -> int:
    """Return MS pipe DN (mm) per IS 15105 pipe schedule."""
    for max_heads, dn in SPRINKLER_PIPE_SCHEDULE:
        if head_count <= max_heads:
            return dn
    return 150

