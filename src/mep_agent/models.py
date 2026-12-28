"""Typed data models for spatial geometry, MEP engineering outputs, and QA/QC logs."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal
from pydantic import BaseModel, Field


class Discipline(str, Enum):
    HVAC = "hvac"
    FIRE = "fire"
    ELECTRICAL = "electrical"
    PLUMBING = "plumbing"


class RoomType(str, Enum):
    OFFICE = "office"
    DOUBLE_HEIGHT_LOBBY = "double_height_lobby"
    LOBBY = "lobby"
    CONFERENCE = "conference"
    CORRIDOR = "corridor"
    STAIRCASE = "staircase"
    LIFT_CORE = "lift_core"
    PLUMBING_SHAFT = "plumbing_shaft"
    ELECTRICAL_ROOM = "electrical_room"
    AHU_ROOM = "ahu_room"
    REFUGE_FLOOR = "refuge_floor"
    BASEMENT = "basement"
    STP = "stp"
    EV_CHARGING = "ev_charging"
    PUMP_ROOM = "pump_room"
    TOILET = "toilet"
    PANTRY = "pantry"
    SERVER_ROOM = "server_room"
    TERRACE = "terrace"
    DG_ROOM = "dg_room"
    RETAIL = "retail"
    GENERIC = "generic"


class Point2D(BaseModel):
    x: float  # meters
    y: float  # meters

    def as_tuple(self) -> tuple[float, float]:
        return (self.x, self.y)


class WallSegment(BaseModel):
    id: str
    start: Point2D
    end: Point2D
    thickness_m: float = 0.2
    is_fire_rated: bool = False
    layer: str = "A-WALL"


class Column(BaseModel):
    id: str
    center: Point2D
    width_m: float
    depth_m: float
    layer: str = "S-COLS"

    @property
    def polygon_coords(self) -> list[tuple[float, float]]:
        hw, hd = self.width_m / 2.0, self.depth_m / 2.0
        return [
            (self.center.x - hw, self.center.y - hd),
            (self.center.x + hw, self.center.y - hd),
            (self.center.x + hw, self.center.y + hd),
            (self.center.x - hw, self.center.y + hd),
        ]


class Room(BaseModel):
    id: str
    name: str
    room_type: RoomType
    polygon: list[tuple[float, float]]  # closed or open ring in meters
    area_m2: float
    width_m: float
    length_m: float
    centroid: Point2D
    ceiling_height_m: float = 3.0
    floor_to_floor_m: float = 4.2
    slab_thickness_m: float = 0.2
    beam_depth_m: float = 0.45
    ceiling_void_mm: float | None = None
    is_double_height: bool = False
    is_pressurized: bool = False
    is_refuge: bool = False
    occupancy_count: int | None = None
    source_layer: str = "A-ROOM"

    @property
    def effective_void_mm(self) -> float:
        """Clear ceiling void depth in mm below structural beam soffit."""
        if self.ceiling_void_mm is not None:
            return self.ceiling_void_mm
        clear_m = (
            self.floor_to_floor_m
            - self.slab_thickness_m
            - self.beam_depth_m
            - self.ceiling_height_m
        )
        return max(0.0, round(clear_m * 1000.0, 1))


class SpatialModel(BaseModel):
    source_file: str
    source_format: Literal["dxf", "pdf", "synthetic"]
    units_original: str = "m"
    scale_factor_to_m: float = 1.0
    floor_plate: list[tuple[float, float]]
    floor_name: str = "LEVEL-1"
    default_floor_to_floor_m: float = 4.2
    default_slab_thickness_m: float = 0.2
    default_beam_depth_m: float = 0.45
    default_ceiling_height_m: float = 3.0
    rooms: list[Room] = Field(default_factory=list)
    walls: list[WallSegment] = Field(default_factory=list)
    columns: list[Column] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    @property
    def double_height_lobbies(self) -> list[Room]:
        return [r for r in self.rooms if r.is_double_height or r.room_type == RoomType.DOUBLE_HEIGHT_LOBBY]

    @property
    def staircases(self) -> list[Room]:
        return [r for r in self.rooms if r.room_type == RoomType.STAIRCASE]

    @property
    def lift_cores(self) -> list[Room]:
        return [r for r in self.rooms if r.room_type == RoomType.LIFT_CORE]

    @property
    def plumbing_shafts(self) -> list[Room]:
        return [r for r in self.rooms if r.room_type == RoomType.PLUMBING_SHAFT]

    @property
    def refuge_floors(self) -> list[Room]:
        return [r for r in self.rooms if r.is_refuge or r.room_type == RoomType.REFUGE_FLOOR]

    def rooms_of_type(self, *room_types: RoomType) -> list[Room]:
        return [r for r in self.rooms if r.room_type in room_types]


class DuctSegment(BaseModel):
    id: str
    service: Literal["supply", "return", "exhaust", "tfa", "pressurization"]
    room_id: str
    start: Point2D
    end: Point2D
    airflow_cfm: float
    width_mm: int
    height_mm: int
    insulation_mm: int
    hanger_clearance_mm: int
    velocity_ms: float
    friction_pa_m: float
    available_void_mm: float
    void_compliant: bool
    aspect_ratio: float
    tag: str
    reference: str
    layer: str
    elevation_mm: float | None = None  # Centerline elevation above FFL (mm)


class PlacedBlock(BaseModel):
    id: str
    discipline: Discipline
    block_name: str
    layer: str
    position: Point2D
    rotation_deg: float = 0.0
    room_id: str | None = None
    tag: str = ""
    attributes: dict[str, Any] = Field(default_factory=dict)


class LinearRun(BaseModel):
    id: str
    discipline: Discipline
    service: str
    layer: str
    points: list[Point2D]
    size_label: str = ""
    tag: str = ""
    room_id: str | None = None
    elevation_mm: float | None = None     # Centerline elevation above FFL (mm)
    outer_width_mm: float | None = None   # Plan outer width (mm)
    outer_height_mm: float | None = None  # Vertical outer height/OD (mm)
    metadata: dict[str, Any] = Field(default_factory=dict)


class EquipmentItem(BaseModel):
    tag: str
    discipline: Discipline
    category: str
    description: str
    room_id: str
    room_name: str
    quantity: int = 1
    position_x_m: float | None = None
    position_y_m: float | None = None
    capacity: str
    electrical_load_kw: float = 0.0
    dimensions_mm: str = ""
    code_reference: str
    notes: str = ""


class CircuitScheduleRow(BaseModel):
    circuit_id: str
    panel_id: str
    room_id: str
    room_name: str
    load_type: str
    connected_kw: float
    demand_factor: float
    demand_kw: float
    phase: Literal["R", "Y", "B", "3PH"]
    voltage_v: int
    power_factor: float
    current_a: float
    breaker_a: int
    cable_size_mm2: str
    cable_ampacity_a: float
    voltage_drop_pct: float
    load_ratio_pct: float
    code_reference: str
    feeder_class: Literal["normal", "hvac_normal", "essential_fire_survival"] = "normal"
    fire_alarm_shutdown: bool = False
    sub_metered: bool = False
    cable_spec: str = "FRLS Cu"


class ValidationSeverity(str, Enum):
    ERROR = "ERROR"
    WARNING = "WARNING"
    INFO = "INFO"


class ValidationIssue(BaseModel):
    check_id: str
    severity: ValidationSeverity
    discipline: Discipline
    rule_code: str
    message: str
    element_id: str | None = None
    room_id: str | None = None
    location: Point2D | None = None
    measured_value: float | str | None = None
    limit_value: float | str | None = None


class ValidationReport(BaseModel):
    source_file: str
    total_checks_run: int
    passed: bool
    error_count: int
    warning_count: int
    info_count: int
    issues: list[ValidationIssue] = Field(default_factory=list)
    summary_by_rule: dict[str, int] = Field(default_factory=dict)


class DisciplineResult(BaseModel):
    discipline: Discipline
    equipment: list[EquipmentItem] = Field(default_factory=list)
    ducts: list[DuctSegment] = Field(default_factory=list)
    linear_runs: list[LinearRun] = Field(default_factory=list)
    blocks: list[PlacedBlock] = Field(default_factory=list)
    circuits: list[CircuitScheduleRow] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)


class RoutingDecision(BaseModel):
    selected_disciplines: list[Discipline]
    reasons: dict[str, list[str]] = Field(default_factory=dict)
    detected_features: dict[str, int] = Field(default_factory=dict)


class MEPDesignOutput(BaseModel):
    spatial_model: SpatialModel
    routing: RoutingDecision
    results: dict[Discipline, DisciplineResult] = Field(default_factory=dict)
    equipment_schedule: list[EquipmentItem] = Field(default_factory=list)
    validation: ValidationReport | None = None
