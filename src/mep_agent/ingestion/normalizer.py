"""Deterministic room classification and annotation parsing helpers."""

from __future__ import annotations

import re
from shapely.geometry import Polygon
from mep_agent.models import Point2D, Room, RoomType


# Ordered keyword rules (most specific first)
_ROOM_TYPE_PATTERNS: list[tuple[RoomType, re.Pattern[str]]] = [
    (RoomType.DOUBLE_HEIGHT_LOBBY, re.compile(r"\b(double[\s\-]*height|dbl[\s\-]*ht|atrium|2x\s*lobby|dh\s*lobby)\b", re.I)),
    (RoomType.REFUGE_FLOOR, re.compile(r"\b(refuge(\s*floor|\s*area)?)\b", re.I)),
    (RoomType.STAIRCASE, re.compile(r"\b(stair(case|well)?|fire\s*stair|exit\s*stair)\b", re.I)),
    (RoomType.LIFT_CORE, re.compile(r"\b(lift(\s*core|\s*lobby|\s*shaft)?|elevator(\s*core|\s*shaft)?)\b", re.I)),
    (RoomType.PLUMBING_SHAFT, re.compile(r"\b(plumb(ing)?\s*shaft|pipe\s*shaft|phe\s*shaft|wet\s*shaft|service\s*shaft)\b", re.I)),
    (RoomType.STP, re.compile(r"\b(stp|sewage\s*treatment|wtp|effluent)\b", re.I)),
    (RoomType.EV_CHARGING, re.compile(r"\b(ev\s*(charg(ing|er)|bay|station)|electric\s*vehicle)\b", re.I)),
    (RoomType.PUMP_ROOM, re.compile(r"\b(pump\s*room|hydropneumatic|fire\s*pump)\b", re.I)),
    (RoomType.DG_ROOM, re.compile(r"\b(dg\s*room|generator\s*room|genset)\b", re.I)),
    (RoomType.ELECTRICAL_ROOM, re.compile(r"\b(elec(trical)?\s*room|lv\s*room|panel\s*room|substation|ht\s*room|ups\s*room)\b", re.I)),
    (RoomType.AHU_ROOM, re.compile(r"\b(ahu\s*room|air\s*handling|hvac\s*room|chiller\s*plant|fahu)\b", re.I)),
    (RoomType.SERVER_ROOM, re.compile(r"\b(server\s*room|data\s*cent(er|re)|it\s*room|idf|mdf|bms\s*room)\b", re.I)),
    (RoomType.BASEMENT, re.compile(r"\b(basement|parking|car\s*park|b1|b2)\b", re.I)),
    (RoomType.TERRACE, re.compile(r"\b(terrace|rooftop|roof\s*deck|open\s*roof)\b", re.I)),
    (RoomType.TOILET, re.compile(r"\b(toilet|wc|restroom|washroom|lavatory)\b", re.I)),
    (RoomType.PANTRY, re.compile(r"\b(pantry|kitchen(ette)?|cafeteria|break\s*room)\b", re.I)),
    (RoomType.CONFERENCE, re.compile(r"\b(conf(erence)?|meeting\s*room|board\s*room|training)\b", re.I)),
    (RoomType.CORRIDOR, re.compile(r"\b(corridor|passage|hallway|foyer)\b", re.I)),
    (RoomType.LOBBY, re.compile(r"\b(lobby|reception)\b", re.I)),
    (RoomType.RETAIL, re.compile(r"\b(retail|shop|showroom|store)\b", re.I)),
    (RoomType.OFFICE, re.compile(r"\b(office|workstation|cabin|open\s*plan|workspace)\b", re.I)),
]

_CH_RE = re.compile(r"\b(?:CH|CLG|CEIL)\s*[:=]\s*(\d+(?:\.\d+)?)\s*(mm|m)?\b", re.I)
_F2F_RE = re.compile(r"\b(?:F2F|FFL)\s*[:=]\s*(\d+(?:\.\d+)?)\s*(mm|m)?\b", re.I)
_VOID_RE = re.compile(r"\b(?:VOID|PLENUM)\s*[:=]\s*(\d+(?:\.\d+)?)\s*(mm|m)?\b", re.I)
_BEAM_RE = re.compile(r"\b(?:BEAM|BM)\s*[:=]\s*(\d+(?:\.\d+)?)\s*(mm|m)?\b", re.I)
_OCC_RE = re.compile(r"\b(?:OCC|PAX)\s*[:=]\s*(\d+)\b", re.I)


def classify_room_type(label: str) -> RoomType:
    """Deterministically map a room label string to a RoomType enum."""
    for room_type, pattern in _ROOM_TYPE_PATTERNS:
        if pattern.search(label):
            return room_type
    return RoomType.GENERIC


def _parse_length_m(val_str: str, unit: str | None) -> float:
    val = float(val_str)
    if unit and unit.lower() == "mm":
        return val / 1000.0
    if not unit and val > 30.0:
        return val / 1000.0
    return val


def extract_room_metadata_from_label(
    label: str,
    default_f2f_m: float,
    default_slab_m: float,
    default_beam_m: float,
    default_ch_m: float,
) -> dict[str, float | int | bool | None]:
    """Extract height, beam depth, ceiling void, and occupancy overrides from text."""
    ch = default_ch_m
    f2f = default_f2f_m
    beam = default_beam_m
    void_mm: float | None = None
    occ: int | None = None

    if m := _CH_RE.search(label):
        ch = _parse_length_m(m.group(1), m.group(2))
    if m := _F2F_RE.search(label):
        f2f = _parse_length_m(m.group(1), m.group(2))
    if m := _BEAM_RE.search(label):
        beam = _parse_length_m(m.group(1), m.group(2))
    if m := _VOID_RE.search(label):
        void_mm = _parse_length_m(m.group(1), m.group(2)) * 1000.0
    if m := _OCC_RE.search(label):
        occ = int(m.group(1))

    room_type = classify_room_type(label)
    is_double = room_type == RoomType.DOUBLE_HEIGHT_LOBBY or bool(
        re.search(r"double[\s\-]*height|dbl[\s\-]*ht", label, re.I)
    )
    if is_double and ch <= default_ch_m:
        ch = max(ch, 6.8)
        f2f = max(f2f, 8.0)

    is_refuge = room_type == RoomType.REFUGE_FLOOR
    is_pressurized = room_type in (RoomType.STAIRCASE, RoomType.LIFT_CORE) and bool(
        re.search(r"pressur|stair|fire", label, re.I) or room_type == RoomType.STAIRCASE
    )

    return {
        "ceiling_height_m": round(ch, 3),
        "floor_to_floor_m": round(f2f, 3),
        "slab_thickness_m": default_slab_m,
        "beam_depth_m": round(beam, 3),
        "ceiling_void_mm": round(void_mm, 1) if void_mm is not None else None,
        "occupancy_count": occ,
        "is_double_height": is_double,
        "is_refuge": is_refuge,
        "is_pressurized": is_pressurized,
    }


def build_room_from_polygon(
    room_id: str,
    name: str,
    coords: list[tuple[float, float]],
    source_layer: str,
    default_f2f_m: float = 4.2,
    default_slab_m: float = 0.2,
    default_beam_m: float = 0.45,
    default_ch_m: float = 3.0,
) -> Room | None:
    """Create a validated Room from 2D polygon coordinates in meters."""
    if len(coords) < 3:
        return None
    poly = Polygon(coords)
    if not poly.is_valid:
        poly = poly.buffer(0)
    if poly.is_empty or poly.area < 0.25:
        return None
    minx, miny, maxx, maxy = poly.bounds
    width_m = round(maxx - minx, 3)
    length_m = round(maxy - miny, 3)
    centroid = poly.centroid
    clean_name = name.splitlines()[0].strip() if name.strip() else room_id
    room_type = classify_room_type(name)
    meta = extract_room_metadata_from_label(
        name, default_f2f_m, default_slab_m, default_beam_m, default_ch_m
    )
    exterior_coords = [(round(x, 4), round(y, 4)) for x, y in list(poly.exterior.coords)[:-1]]
    return Room(
        id=room_id,
        name=clean_name,
        room_type=room_type,
        polygon=exterior_coords,
        area_m2=round(poly.area, 3),
        width_m=width_m,
        length_m=length_m,
        centroid=Point2D(x=round(centroid.x, 4), y=round(centroid.y, 4)),
        source_layer=source_layer,
        **meta,
    )
