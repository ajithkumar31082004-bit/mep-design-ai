"""Reference DXF drafting standards & reusable CAD block library extractor.

Inspects ASCII .dxf files placed in `references/` (e.g. INNOVACX lighting,
NVA Forum PHE, ATE PES Hotel Fire, Olympia Guindy HVAC) and extracts:
- Layer tables (name, ACI color, linetype, lineweight) grouped by discipline
- Reusable CAD BLOCK definitions (normalized into `standards/mep_blocks.dxf`)
- Annotation & legend conventions (text styles, heights, tag formats, leaders)

Also provides `build_baseline_standards()` to generate consultancy-grade
baseline `standards/reference_profile.json` + `standards/mep_blocks.dxf`
encoding the Olympia Guindy HVAC standards (400 mm max duct depth, AHU/TFA/TEF
zoning, basement jet fans, 50 Pa staircase pressurization) and multi-primitive
CAD symbols for all four disciplines before real reference DXFs are supplied.
"""

from __future__ import annotations

import json
import re
import statistics
from collections import Counter
from pathlib import Path
from typing import Any

import ezdxf
from ezdxf.addons import Importer
from ezdxf.enums import TextEntityAlignment

from mep_agent.drafting.layers import MEP_LAYERS, ensure_linetypes_and_layers


# Semantic block role classifier (case-insensitive regexes ordered most specific first)
_BLOCK_ROLE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("beam_detector", re.compile(r"(beam[\s_\-]*det|obd|optical[\s_\-]*beam)", re.I)),
    ("smoke_detector", re.compile(r"(smoke|osd|ion[\s_\-]*det|fa[\s_\-]*sd|\bsd\b|det[\s_\-]*s)", re.I)),
    ("heat_detector", re.compile(r"(heat[\s_\-]*det|hd\b|ror|thermal[\s_\-]*det|det[\s_\-]*h)", re.I)),
    ("sprinkler_head", re.compile(r"(sprk|sprinkler|sp[\s_\-]*head|pendant|upright)", re.I)),
    ("mcp", re.compile(r"(\bmcp\b|manual[\s_\-]*call|break[\s_\-]*glass|bg[\s_\-]*unit)", re.I)),
    ("extinguisher", re.compile(r"(extg|exting|\bfe\b|co2|abc[\s_\-]*ext|dcp)", re.I)),
    ("exit_sign", re.compile(r"(exit[\s_\-]*sign|em[\s_\-]*exit|egress|\bexit\b)", re.I)),
    ("fire_damper", re.compile(r"(\bmfd\b|\bfd\b|fire[\s_\-]*damp|motorized[\s_\-]*damp)", re.I)),
    ("jet_fan", re.compile(r"(jet[\s_\-]*fan|\bjf\b|induction[\s_\-]*fan)", re.I)),
    ("pressurization_fan", re.compile(r"(pressur|\bspf\b|stair[\s_\-]*fan)", re.I)),
    ("exhaust_fan", re.compile(r"(exhaust[\s_\-]*fan|\btef\b|\bexf\b|\bef\b|toilet[\s_\-]*fan)", re.I)),
    ("ahu_unit", re.compile(r"(\bahu\b|\bfahu\b|air[\s_\-]*handl)", re.I)),
    ("supply_diffuser", re.compile(r"(diffuser|sup[\s_\-]*diff|4[\s_\-]*way|sad|cd[\s_\-]*\d)", re.I)),
    ("return_grille", re.compile(r"(return[\s_\-]*grill|\brag\b|\brg\b|grille|rad)", re.I)),
    ("light_fixture_600", re.compile(r"(600x600|2x2|panel[\s_\-]*light|troffer|led[\s_\-]*panel|recessed[\s_\-]*led)", re.I)),
    ("light_downlight", re.compile(r"(down[\s_\-]*light|\bdl\b|spot[\s_\-]*light|ceiling[\s_\-]*light|led[\s_\-]*\d)", re.I)),
    ("light_industrial", re.compile(r"(batten|linear[\s_\-]*led|high[\s_\-]*bay|weather[\s_\-]*proof|tube)", re.I)),
    ("switch_1gang", re.compile(r"(switch|\bsw\b|1[\s_\-]*way|2[\s_\-]*way|gang|sensor[\s_\-]*occ)", re.I)),
    ("conduit_junction", re.compile(r"(junction|\bjb\b|pull[\s_\-]*box|conduit[\s_\-]*box|outlet)", re.I)),
    ("db_panel", re.compile(r"(\bmdb\b|\bsdb\b|\bmcc\b|\bltb\b|\bdb\b|panel|board|feeder)", re.I)),
    ("solar_pv_panel", re.compile(r"(solar|\bpv\b|module|spv)", re.I)),
    ("wc_fixture", re.compile(r"(\bwc\b|water[\s_\-]*closet|commode|ewc|urinal)", re.I)),
    ("wash_basin", re.compile(r"(basin|whb|sink|lavatory|wash)", re.I)),
    ("floor_trap", re.compile(r"(floor[\s_\-]*trap|\bft\b|\bgt\b|gully|nahani|drain[\s_\-]*pt)", re.I)),
    ("plumbing_riser", re.compile(r"(riser|pl[\s_\-]*sh|pipe[\s_\-]*shaft|stack|\brwp\b|\bswp\b|\bwp\b)", re.I)),
)

# Canonical block name used by mep_agent engines -> semantic role
CANONICAL_BLOCK_MAP: dict[str, str] = {
    "SUPPLY_DIFFUSER": "supply_diffuser",
    "RETURN_GRILLE": "return_grille",
    "MOTORIZED_FIRE_DAMPER": "fire_damper",
    "JET_FAN": "jet_fan",
    "AHU_UNIT": "ahu_unit",
    "PRESSURIZATION_FAN": "pressurization_fan",
    "SMOKE_DETECTOR": "smoke_detector",
    "HEAT_DETECTOR": "heat_detector",
    "BEAM_DETECTOR": "beam_detector",
    "SPRINKLER_HEAD": "sprinkler_head",
    "MCP": "mcp",
    "EXTINGUISHER": "extinguisher",
    "EXIT_SIGN": "exit_sign",
    "DB_PANEL": "db_panel",
    "LIGHT_FIXTURE_600": "light_fixture_600",
    "LIGHT_DOWNLIGHT": "light_downlight",
    "LIGHT_INDUSTRIAL": "light_industrial",
    "SWITCH_1GANG": "switch_1gang",
    "CONDUIT_JUNCTION": "conduit_junction",
    "SOLAR_PV_PANEL": "solar_pv_panel",
    "PLUMBING_RISER": "plumbing_riser",
    "WC_FIXTURE": "wc_fixture",
    "WASH_BASIN": "wash_basin",
    "FLOOR_TRAP": "floor_trap",
    "EXHAUST_FAN": "exhaust_fan",
}

_DISC_FILE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("electrical", re.compile(r"(innovacx|light|ltg|elec|power|sld|wiring)", re.I)),
    ("plumbing", re.compile(r"(nva|forum|phe|plumb|drain|water|sanit)", re.I)),
    ("fire", re.compile(r"(ate_pes|hotel|fire|sprk|alarm|fps|fa\b)", re.I)),
    ("hvac", re.compile(r"(olympia|hvac|ac\b|duct|ahu|vent|chilled)", re.I)),
)

_DISC_LAYER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("hvac", re.compile(r"(^m-hvac|^m-exh|duct|ahu|tfa|tef|diff|grille|mfd|jet[\s_\-]*fan|vav|fcu)", re.I)),
    ("fire", re.compile(r"(^f-|sprk|sprinkler|smoke|heat|mcp|hydr|extg|exit|fire|fa[\s_\-]|alarm)", re.I)),
    ("electrical", re.compile(r"(^e-|light|ltg|power|powr|db|mdb|mcc|cable|tray|conduit|switch|solar|pv|ups)", re.I)),
    ("plumbing", re.compile(r"(^p-|phe|plumb|domw|cw|hw|flsh|flush|soil|waste|sanr|drain|rain|rwp|riser|trap|wc)", re.I)),
    ("architectural", re.compile(r"(^a-|^s-|wall|col|door|win|grid|stair|room|slab|floor|hatch|dim|title|border)", re.I)),
)

_TAG_FORMAT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("duct_cfm", re.compile(r"\b\d{3,4}\s*[xX×]\s*\d{3,4}\s*/\s*\d+\s*CFM\b")),
    ("pipe_dn_slope", re.compile(r"\bDN\s*\d{2,3}\b.*(?:1:\d{2,3}|slope)?", re.I)),
    ("pipe_dia_mm", re.compile(r"(?:Ø|DIA\.?|DN)\s*\d{2,3}\s*(?:mm)?", re.I)),
    ("circuit_tag", re.compile(r"\b(?:CKT|DB|MCC|LDB|PDB|ESS)[\s\-]?\d+[A-Z]?\b", re.I)),
    ("lux_or_watt", re.compile(r"\b\d+\s*(?:W|LUX|lm)\b", re.I)),
    ("fire_tag", re.compile(r"\b(?:MCP|SD|HD|OBD|SPR|K-?\d{2,3}|ABC|CO2)\b", re.I)),
)

_LEGEND_HEADER_RE = re.compile(r"\b(legend|symbol|abbreviation|notes|schedule|index|description)\b", re.I)

# Default Olympia Guindy HVAC consultancy standards (always embedded into profile)
OLYMPIA_HVAC_STANDARDS: dict[str, Any] = {
    "reference_name": "Olympia Guindy HVAC Reference Standards",
    "max_duct_depth_mm": 400,
    "main_velocity_max_ms": 7.0,
    "branch_velocity_max_ms": 5.0,
    "runout_velocity_max_ms": 2.5,
    "design_friction_pa_m": 0.85,
    "max_aspect_ratio": 4.0,
    "zoning": ["AHU", "TFA", "TEF"],
    "basement_jet_fan_ach_normal": 6.0,
    "basement_jet_fan_ach_fire": 12.0,
    "staircase_pressurization_pa": 50.0,
    "supply_insulation_mm": 19,
    "return_insulation_mm": 13,
    "hanger_clearance_mm": 50,
}

# Consultancy-grade default symbol specs (layer name, ACI color, linetype, lineweight, description)
CONSULTANCY_EXTENDED_LAYERS: tuple[dict[str, Any], ...] = (
    # Lighting & Electrical layers (INNOVACX-style consultancy naming)
    {"name": "E-LTG-FIXT", "color": 2, "linetype": "CONTINUOUS", "lineweight": 20, "discipline": "electrical", "description": "LED Lighting fixtures (600x600 / downlight / batten)"},
    {"name": "E-LTG-SWCH", "color": 30, "linetype": "CONTINUOUS", "lineweight": 18, "discipline": "electrical", "description": "Lighting switches & occupancy sensors"},
    {"name": "E-LTG-CIRC", "color": 3, "linetype": "DASHED", "lineweight": 15, "discipline": "electrical", "description": "Lighting circuit conduit & wiring loops"},
    {"name": "M-HVAC-SUPD", "color": 3, "linetype": "CONTINUOUS", "lineweight": 35, "discipline": "hvac", "description": "Supply air ducts & diffusers (Green - INNOVACX/ATE RCP)"},
    {"name": "M-HVAC-RETD", "color": 30, "linetype": "DASHED", "lineweight": 25, "discipline": "hvac", "description": "Return air ducts & grilles (Orange - INNOVACX/ATE RCP)"},
    {"name": "E-POWR-PNL", "color": 2, "linetype": "CONTINUOUS", "lineweight": 35, "discipline": "electrical", "description": "MDB-01, HVAC-MCC, ESS-FS-PNL, LDB & ELDB panels"},
    {"name": "E-CABLE-TRAY", "color": 4, "linetype": "DASHED", "lineweight": 30, "discipline": "electrical", "description": "150mm/200mm+ electrical cable trays (Cyan - INNOVACX)"},
    {"name": "E-SOLAR-PV", "color": 5, "linetype": "CONTINUOUS", "lineweight": 25, "discipline": "electrical", "description": "Terrace Solar PV array modules"},
    {"name": "E-SOLAR-EXCL", "color": 1, "linetype": "DASHED", "lineweight": 30, "discipline": "electrical", "description": "1/3 Terrace Solar PV exclusion zone"},
    {"name": "E-ANNO", "color": 2, "linetype": "CONTINUOUS", "lineweight": 13, "discipline": "electrical", "description": "Electrical & lighting annotations (LDB-R/Y/B, ELDB-C)"},

    # Plumbing / PHE layers (NVA Forum PHE consultancy conventions)
    {"name": "P-RISER", "color": 5, "linetype": "CONTINUOUS", "lineweight": 35, "discipline": "plumbing", "description": "Vertical plumbing shaft risers (PL-SH / OB-PHE)"},
    {"name": "P-DOMW-PIPE", "color": 150, "linetype": "CONTINUOUS", "lineweight": 25, "discipline": "plumbing", "description": "Domestic cold water supply (CWS / DWS)"},
    {"name": "P-DOMW-HW", "color": 10, "linetype": "CENTER", "lineweight": 25, "discipline": "plumbing", "description": "Domestic hot water supply (HWS)"},
    {"name": "P-FLSH-PIPE", "color": 212, "linetype": "DASHED", "lineweight": 25, "discipline": "plumbing", "description": "Flushing water supply (FWS - Magenta accent)"},
    {"name": "P-SANR-PIPE", "color": 94, "linetype": "DASHED", "lineweight": 25, "discipline": "plumbing", "description": "Soil & waste pipe (SP / WP) with slope"},
    {"name": "P-RAIN-PIPE", "color": 140, "linetype": "CENTER", "lineweight": 25, "discipline": "plumbing", "description": "Rainwater down-take & terrace drainage (RWP)"},
    {"name": "P-SANR-FIXT", "color": 94, "linetype": "CONTINUOUS", "lineweight": 20, "discipline": "plumbing", "description": "PHE sanitary fixtures, FT, CO, AV"},
    {"name": "P-ANNO", "color": 150, "linetype": "CONTINUOUS", "lineweight": 13, "discipline": "plumbing", "description": "PHE pipe dia (Ø) & drop-height tags"},

    # Fire & Safety layers (ATE PES Hotel Fire Sheet 8 conventions)
    {"name": "F-FA-DET", "color": 1, "linetype": "CONTINUOUS", "lineweight": 20, "discipline": "fire", "description": "IS 2189 smoke/heat/beam detectors"},
    {"name": "F-FA-MCP", "color": 1, "linetype": "CONTINUOUS", "lineweight": 25, "discipline": "fire", "description": "Manual call points (<= 30 m travel, 150x200mm sign)"},
    {"name": "F-SPRK-HEAD", "color": 240, "linetype": "CONTINUOUS", "lineweight": 25, "discipline": "fire", "description": "IS 15105 sprinkler heads K80-68C (Crimson - Sheet 8)"},
    {"name": "F-SPRK-PIPE", "color": 1, "linetype": "CENTER", "lineweight": 30, "discipline": "fire", "description": "Sprinkler main & branch piping (25Ø-150Ø)"},
    {"name": "F-EXTG", "color": 20, "linetype": "CONTINUOUS", "lineweight": 25, "discipline": "fire", "description": "IS 2190 ABC 6kg / CO2 4.5kg / Foam 9L / Clean Agent"},
    {"name": "F-EXIT-SIGN", "color": 3, "linetype": "CONTINUOUS", "lineweight": 25, "discipline": "fire", "description": "LED EXIT / FIRE EXIT signages (150x400mm)"},
    {"name": "F-ANNO", "color": 1, "linetype": "CONTINUOUS", "lineweight": 13, "discipline": "fire", "description": "Fire & safety tags"},
)


def classify_file_discipline(path: Path) -> str:
    stem = path.stem
    for disc, pattern in _DISC_FILE_PATTERNS:
        if pattern.search(stem):
            return disc
    return "general"


def classify_layer_discipline(layer_name: str, fallback: str = "other") -> str:
    for disc, pattern in _DISC_LAYER_PATTERNS:
        if pattern.search(layer_name):
            return disc
    return fallback


def classify_block_role(block_name: str) -> str:
    for role, pattern in _BLOCK_ROLE_PATTERNS:
        if pattern.search(block_name):
            return role
    return "other"


def _clean_text(raw: str) -> str:
    txt = raw.replace("\\P", " ").replace("{", "").replace("}", "")
    txt = re.sub(r"\\[A-Za-z][^;]*;", "", txt).strip()
    return txt


def _block_stats(blk) -> tuple[int, dict[str, float] | None]:
    count = 0
    xs: list[float] = []
    ys: list[float] = []
    for e in blk:
        count += 1
        t = e.dxftype()
        try:
            if t == "LINE":
                xs.extend([float(e.dxf.start.x), float(e.dxf.end.x)])
                ys.extend([float(e.dxf.start.y), float(e.dxf.end.y)])
            elif t == "LWPOLYLINE":
                for p in e.get_points("xy"):
                    xs.append(float(p[0]))
                    ys.append(float(p[1]))
            elif t in ("CIRCLE", "ARC"):
                cx, cy, r = float(e.dxf.center.x), float(e.dxf.center.y), float(e.dxf.radius)
                xs.extend([cx - r, cx + r])
                ys.extend([cy - r, cy + r])
        except Exception:
            continue
    if xs and ys:
        return count, {
            "width": round(max(xs) - min(xs), 4),
            "height": round(max(ys) - min(ys), 4),
        }
    return count, None


def _register_consultancy_blocks(doc: ezdxf.document.Drawing) -> list[dict[str, Any]]:
    """Create detailed multi-primitive Indian consultancy MEP blocks (in meters)."""
    catalog: list[dict[str, Any]] = []

    def new_blk(name: str, role: str, discipline: str, description: str):
        if name in doc.blocks:
            return None
        catalog.append({
            "name": name,
            "role": role,
            "discipline": discipline,
            "source_file": "consultancy_baseline_olympia_guindy",
            "description": description,
        })
        return doc.blocks.new(name=name)

    # --- HVAC (Olympia Guindy consultancy symbols) ---
    if b := new_blk("SUPPLY_DIFFUSER", "supply_diffuser", "hvac", "4-Way Ceiling Supply Air Diffuser (600x600)"):
        b.add_lwpolyline([(-0.30, -0.30), (0.30, -0.30), (0.30, 0.30), (-0.30, 0.30)], close=True)
        b.add_lwpolyline([(-0.20, -0.20), (0.20, -0.20), (0.20, 0.20), (-0.20, 0.20)], close=True)
        b.add_line((-0.30, -0.30), (0.30, 0.30))
        b.add_line((-0.30, 0.30), (0.30, -0.30))
        # Directional flow ticks at four corners
        for sx, sy in ((1, 1), (-1, 1), (-1, -1), (1, -1)):
            b.add_line((sx * 0.14, sy * 0.24), (sx * 0.24, sy * 0.24))
            b.add_line((sx * 0.24, sy * 0.14), (sx * 0.24, sy * 0.24))

    if b := new_blk("RETURN_GRILLE", "return_grille", "hvac", "Return Air Grille / Louvered Exhaust"):
        b.add_lwpolyline([(-0.30, -0.30), (0.30, -0.30), (0.30, 0.30), (-0.30, 0.30)], close=True)
        b.add_line((-0.30, -0.30), (0.30, 0.30))
        for y in (-0.18, -0.06, 0.06, 0.18):
            b.add_line((-0.26, y), (0.26, y))

    if b := new_blk("MOTORIZED_FIRE_DAMPER", "fire_damper", "hvac", "2-Hr Motorized Fire Damper (MFD)"):
        b.add_lwpolyline([(-0.30, -0.22), (0.30, -0.22), (0.30, 0.22), (-0.30, 0.22)], close=True)
        b.add_line((-0.30, -0.22), (0.30, 0.22))
        b.add_line((-0.30, 0.22), (0.30, -0.22))
        b.add_circle((0.0, 0.34), radius=0.12)
        b.add_text("M", dxfattribs={"height": 0.13}).set_placement((0.0, 0.34), align=TextEntityAlignment.MIDDLE_CENTER)

    if b := new_blk("JET_FAN", "jet_fan", "hvac", "Basement Induction Jet Fan (50 N / 6-12 ACH)"):
        b.add_lwpolyline([(-0.60, -0.24), (0.60, -0.24), (0.60, 0.24), (-0.60, 0.24)], close=True)
        b.add_lwpolyline([(-0.72, -0.30), (-0.60, -0.24)], close=False)
        b.add_lwpolyline([(-0.72, 0.30), (-0.60, 0.24)], close=False)
        b.add_line((-0.38, 0.0), (0.42, 0.0))
        b.add_lwpolyline([(0.20, 0.15), (0.44, 0.0), (0.20, -0.15)], close=False)

    if b := new_blk("AHU_UNIT", "ahu_unit", "hvac", "Double-Skin Air Handling Unit (AHU)"):
        b.add_lwpolyline([(-1.25, -0.75), (1.25, -0.75), (1.25, 0.75), (-1.25, 0.75)], close=True)
        b.add_line((-0.45, -0.75), (-0.45, 0.75))  # Filter/coil divider
        b.add_line((-1.25, -0.75), (-0.45, 0.75))
        b.add_circle((0.40, 0.0), radius=0.42)
        b.add_lwpolyline([(0.20, -0.35), (0.72, 0.0), (0.20, 0.35)], close=True)

    if b := new_blk("PRESSURIZATION_FAN", "pressurization_fan", "hvac", "Staircase Pressurization Fan (50 Pa)"):
        b.add_circle((0.0, 0.0), radius=0.40)
        b.add_lwpolyline([(-0.26, -0.28), (0.30, 0.0), (-0.26, 0.28)], close=True)
        b.add_line((-0.48, 0.0), (-0.40, 0.0))
        b.add_line((0.40, 0.0), (0.48, 0.0))

    if b := new_blk("EXHAUST_FAN", "exhaust_fan", "hvac", "TEF / Mandatory Local Exhaust Fan"):
        b.add_circle((0.0, 0.0), radius=0.28)
        b.add_circle((0.0, 0.0), radius=0.07)
        for dx, dy in ((0.20, 0.20), (-0.20, 0.20), (-0.20, -0.20), (0.20, -0.20)):
            b.add_line((0.0, 0.0), (dx, dy))

    # --- Fire & Life Safety (ATE PES Hotel-style symbols) ---
    if b := new_blk("SMOKE_DETECTOR", "smoke_detector", "fire", "IS 2189 Optical Smoke Detector (OSD)"):
        b.add_circle((0.0, 0.0), radius=0.24)
        b.add_circle((0.0, 0.0), radius=0.14)
        b.add_text("S", dxfattribs={"height": 0.16}).set_placement((0.0, 0.0), align=TextEntityAlignment.MIDDLE_CENTER)

    if b := new_blk("HEAT_DETECTOR", "heat_detector", "fire", "IS 2189 Heat Detector (RoR / Fixed Temp)"):
        b.add_circle((0.0, 0.0), radius=0.24)
        b.add_line((-0.17, -0.17), (0.17, 0.17))
        b.add_text("H", dxfattribs={"height": 0.15}).set_placement((0.0, 0.0), align=TextEntityAlignment.MIDDLE_CENTER)

    if b := new_blk("BEAM_DETECTOR", "beam_detector", "fire", "IS 2189 Optical Beam Detector (>6m height)"):
        b.add_lwpolyline([(-0.38, -0.20), (0.38, -0.20), (0.38, 0.20), (-0.38, 0.20)], close=True)
        b.add_circle((-0.18, 0.0), radius=0.08)
        b.add_circle((0.18, 0.0), radius=0.08)
        b.add_line((-0.10, 0.0), (0.10, 0.0))

    if b := new_blk("SPRINKLER_HEAD", "sprinkler_head", "fire", "IS 15105 Automatic Sprinkler Head (K-80/115)"):
        b.add_circle((0.0, 0.0), radius=0.15)
        b.add_circle((0.0, 0.0), radius=0.05)
        for dx, dy in ((0.26, 0), (-0.26, 0), (0, 0.26), (0, -0.26), (0.18, 0.18), (-0.18, 0.18), (-0.18, -0.18), (0.18, -0.18)):
            b.add_line((dx * 0.58, dy * 0.58), (dx, dy))

    if b := new_blk("MCP", "mcp", "fire", "Addressable Manual Call Point (1.4m AFFL)"):
        b.add_lwpolyline([(-0.24, -0.24), (0.24, -0.24), (0.24, 0.24), (-0.24, 0.24)], close=True)
        b.add_circle((0.0, 0.0), radius=0.16)
        b.add_line((-0.16, 0.0), (0.16, 0.0))
        b.add_line((0.0, -0.16), (0.0, 0.16))

    if b := new_blk("EXTINGUISHER", "extinguisher", "fire", "IS 2190 ABC / CO2 Fire Extinguisher"):
        b.add_lwpolyline([(0.0, 0.30), (-0.26, -0.22), (0.26, -0.22)], close=True)
        b.add_lwpolyline([(0.0, 0.18), (-0.14, -0.12), (0.14, -0.12)], close=True)

    if b := new_blk("EXIT_SIGN", "exit_sign", "fire", "Illuminated Emergency Exit Sign (3h Battery)"):
        b.add_lwpolyline([(-0.42, -0.18), (0.42, -0.18), (0.42, 0.18), (-0.42, 0.18)], close=True)
        b.add_line((-0.24, 0.0), (0.24, 0.0))
        b.add_lwpolyline([(0.08, 0.10), (0.24, 0.0), (0.08, -0.10)], close=False)

    # --- Electrical & Lighting (INNOVACX-style symbols) ---
    if b := new_blk("LIGHT_FIXTURE_600", "light_fixture_600", "electrical", "600x600 Recessed LED Panel (36W / 4000lm)"):
        b.add_lwpolyline([(-0.30, -0.30), (0.30, -0.30), (0.30, 0.30), (-0.30, 0.30)], close=True)
        b.add_lwpolyline([(-0.22, -0.22), (0.22, -0.22), (0.22, 0.22), (-0.22, 0.22)], close=True)
        b.add_line((-0.30, -0.30), (0.30, 0.30))

    if b := new_blk("LIGHT_DOWNLIGHT", "light_downlight", "electrical", "Recessed LED Downlight (15W / 1600lm)"):
        b.add_circle((0.0, 0.0), radius=0.18)
        b.add_circle((0.0, 0.0), radius=0.10)
        b.add_line((-0.18, 0.0), (0.18, 0.0))
        b.add_line((0.0, -0.18), (0.0, 0.18))

    if b := new_blk("LIGHT_INDUSTRIAL", "light_industrial", "electrical", "Linear LED Batten / Weatherproof (40W / 4800lm)"):
        b.add_lwpolyline([(-0.60, -0.10), (0.60, -0.10), (0.60, 0.10), (-0.60, 0.10)], close=True)
        b.add_line((-0.60, 0.0), (0.60, 0.0))

    if b := new_blk("SWITCH_1GANG", "switch_1gang", "electrical", "Lighting Control Switch / Sensor (1.2m AFFL)"):
        b.add_circle((0.0, 0.0), radius=0.13)
        b.add_line((0.09, 0.09), (0.24, 0.24))
        b.add_line((0.24, 0.24), (0.32, 0.18))

    if b := new_blk("CONDUIT_JUNCTION", "conduit_junction", "electrical", "Ceiling Conduit Junction Box (JB)"):
        b.add_circle((0.0, 0.0), radius=0.12)
        b.add_line((-0.16, -0.16), (0.16, 0.16))
        b.add_line((-0.16, 0.16), (0.16, -0.16))

    if b := new_blk("DB_PANEL", "db_panel", "electrical", "Distribution Board / MCC / Essential Panel"):
        b.add_lwpolyline([(-0.55, -0.28), (0.55, -0.28), (0.55, 0.28), (-0.55, 0.28)], close=True)
        b.add_lwpolyline([(-0.55, -0.28), (0.55, 0.28), (0.55, -0.28)], close=True)
        b.add_line((-0.55, 0.0), (0.55, 0.0))

    if b := new_blk("SOLAR_PV_PANEL", "solar_pv_panel", "electrical", "550 Wp Mono-PERC Solar PV Module (2280x1130)"):
        hw, hh = 1.14, 0.565
        b.add_lwpolyline([(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)], close=True)
        b.add_line((-hw, 0.0), (hw, 0.0))
        for x in (-hw / 2.0, 0.0, hw / 2.0):
            b.add_line((x, -hh), (x, hh))

    # --- Plumbing / PHE (NVA Forum-style symbols) ---
    if b := new_blk("PLUMBING_RISER", "plumbing_riser", "plumbing", "Vertical Plumbing Shaft Riser (PL-SH: CW/HW/SW/RW)"):
        b.add_circle((0.0, 0.0), radius=0.30)
        b.add_circle((0.0, 0.0), radius=0.16)
        b.add_line((-0.38, 0.0), (0.38, 0.0))
        b.add_line((0.0, -0.38), (0.0, 0.38))

    if b := new_blk("WC_FIXTURE", "wc_fixture", "plumbing", "Water Closet (WC) - 3 WSFU / 4 DFU"):
        b.add_lwpolyline([(-0.22, 0.16), (0.22, 0.16), (0.22, 0.34), (-0.22, 0.34)], close=True)  # Cistern
        b.add_lwpolyline([(-0.18, 0.16), (-0.18, -0.14), (0.0, -0.28), (0.18, -0.14), (0.18, 0.16)], close=True)

    if b := new_blk("WASH_BASIN", "wash_basin", "plumbing", "Wash Hand Basin (WHB) - 1 WSFU / 2 DFU"):
        b.add_lwpolyline([(-0.26, -0.18), (0.26, -0.18), (0.26, 0.18), (-0.26, 0.18)], close=True)
        b.add_circle((0.0, -0.02), radius=0.10)
        b.add_circle((0.0, 0.12), radius=0.03)

    if b := new_blk("FLOOR_TRAP", "floor_trap", "plumbing", "Floor Trap / Nahani Trap (FT) - 2 DFU"):
        b.add_lwpolyline([(-0.18, -0.18), (0.18, -0.18), (0.18, 0.18), (-0.18, 0.18)], close=True)
        b.add_circle((0.0, 0.0), radius=0.11)
        b.add_line((-0.11, 0.0), (0.11, 0.0))

    return catalog


def build_baseline_standards(output_dir: str | Path = "standards") -> tuple[Path, Path]:
    """Generate baseline consultancy `reference_profile.json` and `mep_blocks.dxf`.

    Used before real reference DXFs are dropped into `references/`, and encodes
    Olympia Guindy HVAC reference standards (400 mm max duct depth, AHU/TFA/TEF).
    """
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    blocks_path = out_dir / "mep_blocks.dxf"
    profile_path = out_dir / "reference_profile.json"

    doc = ezdxf.new(dxfversion="R2018")
    doc.header["$INSUNITS"] = 6
    ensure_linetypes_and_layers(doc)
    for lspec in CONSULTANCY_EXTENDED_LAYERS:
        if lspec["name"] not in doc.layers:
            doc.layers.add(
                name=lspec["name"],
                color=lspec["color"],
                linetype=lspec["linetype"],
                lineweight=lspec["lineweight"],
            )
    catalog = _register_consultancy_blocks(doc)
    doc.saveas(str(blocks_path))

    # Build discipline-grouped layer table
    layers_by_discipline: dict[str, dict[str, dict[str, Any]]] = {
        "hvac": {},
        "fire": {},
        "electrical": {},
        "plumbing": {},
        "architectural": {},
    }
    for spec in MEP_LAYERS:
        disc = classify_layer_discipline(spec.name, fallback="architectural")
        if disc not in layers_by_discipline:
            layers_by_discipline[disc] = {}
        layers_by_discipline[disc][spec.name] = {
            "color": spec.color,
            "linetype": spec.linetype,
            "lineweight": spec.lineweight,
            "description": spec.description,
            "source_file": "consultancy_baseline_olympia_guindy",
        }
    for lspec in CONSULTANCY_EXTENDED_LAYERS:
        disc = lspec["discipline"]
        layers_by_discipline[disc][lspec["name"]] = {
            "color": lspec["color"],
            "linetype": lspec["linetype"],
            "lineweight": lspec["lineweight"],
            "description": lspec["description"],
            "source_file": "consultancy_baseline_olympia_guindy",
        }

    block_role_map = {role: blk_name for blk_name, role in CANONICAL_BLOCK_MAP.items()}

    profile: dict[str, Any] = {
        "schema_version": "1.0",
        "source_mode": "consultancy_baseline_olympia_guindy",
        "reference_files": [],
        "expected_reference_files": [
            "references/INNOVACX_7th_LIGHTING_LAYOUT_R1.dxf",
            "references/03_NVA_FORUM_PHE_LAYOUT.dxf",
            "references/ATE_PES_HOTEL_4TH_FLOOR_FIRE_LAYOUT.dxf",
        ],
        "blocks_library_dxf": str(blocks_path),
        "hvac_standards": OLYMPIA_HVAC_STANDARDS,
        "layers_by_discipline": layers_by_discipline,
        "blocks": catalog,
        "block_role_map": block_role_map,
        "annotations": {
            "text_styles": ["STANDARD"],
            "text_heights_m": {
                "room_label": 0.28,
                "duct_tag": 0.20,
                "device_tag": 0.13,
                "pipe_tag": 0.16,
                "legend_title": 0.42,
                "legend_header": 0.26,
                "legend_item": 0.18,
            },
            "tag_formats": {
                "duct_cfm": "650x400 / 3200 CFM",
                "pipe_dn_slope": "DN100 @ 1:60",
                "circuit_tag": "CKT-001 / 16A / 2.5mm2 Cu",
                "lighting_tag": "LED 600x600 / 36W",
                "fire_tag": "SP-LH (K-80) / MCP 1.4m AFFL",
            },
            "leader_style": {"has_leaders": True, "arrow_size_m": 0.15},
            "legend_conventions": {
                "placement": "right_of_floor_plate",
                "columns": ["Symbol", "Code / Tag", "Layer", "Description"],
                "header_titles": ["LEGEND & SYMBOLS", "HVAC", "FIRE & SAFETY", "ELECTRICAL & LIGHTING", "PLUMBING / PHE"],
            },
        },
    }
    profile_path.write_text(json.dumps(profile, indent=2), encoding="utf-8")
    return profile_path, blocks_path


# Real ATE / UAA Design Studio consultancy conventions extracted from uploaded PDFs
ATE_CONSULTANCY_CONVENTIONS: dict[str, Any] = {
    "electrical_lighting": {
        "source_drawing": "INNOVACX_7th_LIGHTING_LAYOUT-R1.pdf",
        "circuit_prefixes": {"normal_lighting": "LDB", "emergency_lighting": "ELDB", "phases": ["R", "Y", "B"]},
        "cable_tray_labels": ["150mm ELECTRICAL CABLE TRAY", "200mm ELECTRICAL CABLE TRAY", "COMMUNICATION TRAY"],
        "hvac_tag_style": "CSU-12.5TR 5000CFM / 1830W x 1070D x 650H | SAG-262.5CFMx4NOS / 400x150",
        "shaft_labels": ["R.H.F.A SHAFT", "ELE. SHAFT", "HVAC SHAFT", "FIRE SHAFT"],
    },
    "plumbing_phe": {
        "source_drawing": "03_NVA-FORUM-_PHE_LAYOUT_(1).pdf",
        "pipe_abbreviations": {
            "DWS": "Domestic Water Supply",
            "CWS": "Cold Water Supply",
            "HWS": "Hot Water Supply",
            "FWS": "Flushing Water Supply",
            "WP": "Waste Pipe",
            "SP": "Soil Pipe",
            "FT": "Floor Trap",
            "CO": "Cleanout Plug",
            "AV": "Angle Valve",
        },
        "diameter_notation": "{dn}Ø {service}",
        "drop_heights_mm": {"wash_basin_dws": 450, "flush_valve_fws": 1200, "cistern_fws": 1050},
        "sunken_slab_mm": 450,
    },
    "fire_safety": {
        "source_drawing": "8.pdf (Fire & Life Safety Layout)",
        "pipe_legend_diameters_mm": [25, 32, 40, 50, 65, 80, 100, 150],
        "sprinkler_specs": ["Upright/Pendant K80-68C", "K80-79C", "K80-141C", "Dry-type K80-141C"],
        "signage_specs": {
            "EXIT_LED": "150x400mm",
            "FIRE_EXIT_LED": "150x400mm",
            "ARROW_HANGING_LED": "150x400mm",
            "NO_LIFT_USE_STAIR_PHOTOLUM": "250x300mm",
            "HYDRANT_HOSE_REEL_PHOTOLUM": "150x200mm",
            "MCP_PHOTOLUM": "150x200mm",
            "EXTINGUISHER_PHOTOLUM": "150x200mm",
        },
        "extinguisher_catalog": [
            "ABC Stored Pressure 6KG with signages",
            "CO2 4.5KG with signages",
            "Mechanical Foam 9LTR with signages",
            "CO2 9LTR with signages",
            "Clean Agent 4KG with signages",
            "Clean Agent Ceiling Mounted 5KG",
        ],
        "terrace_clearance_note": "Terrace kept clear of horizontal pipes and fans except near head rooms; coordinate topmost floor void.",
    },
}

_ACI_PALETTE: tuple[tuple[int, tuple[int, int, int]], ...] = (
    (1, (255, 0, 0)),
    (2, (255, 255, 0)),
    (3, (0, 255, 0)),
    (4, (0, 255, 255)),
    (5, (0, 0, 255)),
    (6, (255, 0, 255)),
    (7, (0, 0, 0)),
    (8, (128, 128, 128)),
    (9, (192, 192, 192)),
    (11, (255, 127, 127)),
    (30, (255, 127, 0)),
    (92, (0, 149, 0)),
    (212, (147, 3, 154)),
    (240, (255, 36, 91)),
)


def _rgb_to_aci(rgb: tuple[int, int, int]) -> int:
    """Map an RGB triplet to the nearest common AutoCAD ACI color index."""
    best_aci = 7
    best_dist = float("inf")
    for aci, ref_rgb in _ACI_PALETTE:
        d = (rgb[0] - ref_rgb[0]) ** 2 + (rgb[1] - ref_rgb[1]) ** 2 + (rgb[2] - ref_rgb[2]) ** 2
        if d < best_dist:
            best_dist = d
            best_aci = aci
    return best_aci


def extract_pdf_style_summary(pdf_path: str | Path) -> dict[str, Any]:
    """Extract vector color palette (RGB + ACI), lineweights, and text tokens from a plotted CAD PDF."""
    import pymupdf
    p = Path(pdf_path)
    doc = pymupdf.open(str(p))
    page = doc[0]
    colors: Counter[tuple[int, int, int]] = Counter()
    widths_pt: Counter[float] = Counter()
    drawings = page.get_drawings()
    for d in drawings:
        if c := d.get("color"):
            rgb = tuple(int(round(x * 255)) for x in c)
            colors[rgb] += 1
        if (w := d.get("width")) is not None:
            widths_pt[round(float(w), 2)] += 1

    raw_text = page.get_text("text") or ""
    uniq_lines = sorted(set(ln.strip() for ln in raw_text.splitlines() if ln.strip()))
    doc.close()

    top_palette = [
        {"rgb": list(rgb), "aci": _rgb_to_aci(rgb), "count": cnt}
        for rgb, cnt in colors.most_common(10)
    ]
    top_widths_mm = [
        {"width_pt": w, "lineweight_100mm": int(round(w * 0.3528 * 100)), "count": cnt}
        for w, cnt in widths_pt.most_common(6)
    ]

    # Infer discipline with additional check on PDF contents
    disc = classify_file_discipline(p)
    if disc == "general":
        joined = " ".join(uniq_lines).upper()
        if "SPRINKLER" in joined or "EXTINGUISHER" in joined or "PIPE LEGEND" in joined or "FIRE" in joined:
            disc = "fire"
        elif "SUNKEN" in joined or "PHE" in joined or "DWS" in joined:
            disc = "plumbing"
        elif "LDB" in joined or "ELDB" in joined or "CABLE TRAY" in joined:
            disc = "electrical"

    return {
        "file": p.name,
        "discipline": disc,
        "vector_drawings": len(drawings),
        "palette": top_palette,
        "lineweights": top_widths_mm,
        "unique_text_count": len(uniq_lines),
        "sample_tokens": uniq_lines[:35],
    }


def extract_reference_standards(
    references_dir: str | Path = "references",
    output_dir: str | Path = "standards",
    reference_paths: list[str | Path] | None = None,
) -> tuple[Path, Path]:
    """Extract CAD layers, reusable BLOCK definitions, and PDF/DXF drafting styles.

    Scans both `.dxf` and `.pdf` reference drawings in `references_dir` (or explicit
    `reference_paths`). Falls back to `build_baseline_standards()` if no references exist.
    """
    if reference_paths is not None:
        all_paths = [Path(rp) for rp in reference_paths if Path(rp).exists()]
        dxf_files = sorted(p for p in all_paths if p.suffix.lower() == ".dxf")
        pdf_files = sorted(p for p in all_paths if p.suffix.lower() == ".pdf")
    else:
        ref_dir = Path(references_dir)
        dxf_files = sorted(ref_dir.glob("*.dxf")) if ref_dir.exists() else []
        pdf_files = sorted(ref_dir.glob("*.pdf")) if ref_dir.exists() else []

    if not dxf_files and not pdf_files:
        return build_baseline_standards(output_dir)

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    blocks_path = out_dir / "mep_blocks.dxf"
    profile_path = out_dir / "reference_profile.json"

    # Start library from baseline so unprovided disciplines (e.g. HVAC) still have complete symbols
    target_doc = ezdxf.new(dxfversion="R2018")
    target_doc.header["$INSUNITS"] = 6
    ensure_linetypes_and_layers(target_doc)
    for lspec in CONSULTANCY_EXTENDED_LAYERS:
        if lspec["name"] not in target_doc.layers:
            target_doc.layers.add(
                name=lspec["name"],
                color=lspec["color"],
                linetype=lspec["linetype"],
                lineweight=lspec["lineweight"],
            )
    baseline_catalog = _register_consultancy_blocks(target_doc)

    layers_by_discipline: dict[str, dict[str, dict[str, Any]]] = {
        "electrical": {},
        "plumbing": {},
        "fire": {},
        "hvac": {},
        "architectural": {},
        "other": {},
    }
    # Pre-seed consultancy extended layers (real DXF layers overwrite matching names below)
    for spec in MEP_LAYERS:
        disc = classify_layer_discipline(spec.name, fallback="architectural")
        layers_by_discipline.setdefault(disc, {})[spec.name] = {
            "color": spec.color,
            "linetype": spec.linetype,
            "lineweight": spec.lineweight,
            "description": spec.description,
            "source_file": "consultancy_baseline_olympia_guindy",
        }
    for lspec in CONSULTANCY_EXTENDED_LAYERS:
        layers_by_discipline.setdefault(lspec["discipline"], {})[lspec["name"]] = {
            "color": lspec["color"],
            "linetype": lspec["linetype"],
            "lineweight": lspec["lineweight"],
            "description": lspec["description"],
            "source_file": "consultancy_pdf_palette",
        }

    extracted_blocks: list[dict[str, Any]] = []
    block_role_map: dict[str, str] = {role: blk for blk, role in CANONICAL_BLOCK_MAP.items()}
    text_styles: set[str] = set()
    heights_by_disc: dict[str, list[float]] = {}
    tag_examples: dict[str, list[str]] = {k: [] for k, _ in _TAG_FORMAT_PATTERNS}
    legend_headers: list[str] = []
    leader_count = 0
    leader_arrow_sizes: list[float] = []
    ref_filenames: list[str] = []
    pdf_summaries: list[dict[str, Any]] = []

    for dxf_file in dxf_files:
        ref_filenames.append(dxf_file.name)
        file_disc = classify_file_discipline(dxf_file)
        src_doc = ezdxf.readfile(str(dxf_file))
        msp = src_doc.modelspace()

        layer_counts = Counter(str(e.dxf.layer) for e in msp)

        for layer in src_doc.layers:
            lname = str(layer.dxf.name)
            if lname.startswith("*") or lname == "Defpoints":
                continue
            disc = classify_layer_discipline(lname, fallback=file_disc if file_disc != "general" else "other")
            layers_by_discipline.setdefault(disc, {})
            layers_by_discipline[disc][lname] = {
                "color": int(layer.dxf.color),
                "linetype": str(layer.dxf.linetype),
                "lineweight": int(getattr(layer.dxf, "lineweight", -3)),
                "entity_count": int(layer_counts.get(lname, 0)),
                "source_file": dxf_file.name,
            }

        for st in src_doc.styles:
            text_styles.add(str(st.dxf.name))

        for e in msp:
            t = e.dxftype()
            if t in ("TEXT", "MTEXT"):
                raw = e.dxf.text if t == "TEXT" else e.text
                txt = _clean_text(raw)
                h = float(getattr(e.dxf, "height", 0.0) or getattr(e.dxf, "char_height", 0.0) or 0.0)
                if h > 0:
                    edisc = classify_layer_discipline(str(e.dxf.layer), fallback=file_disc)
                    heights_by_disc.setdefault(edisc, []).append(round(h, 4))
                if txt:
                    for tk, pat in _TAG_FORMAT_PATTERNS:
                        if pat.search(txt) and txt not in tag_examples[tk] and len(tag_examples[tk]) < 8:
                            tag_examples[tk].append(txt[:80])
                    if _LEGEND_HEADER_RE.search(txt) and len(txt) <= 45 and txt not in legend_headers and len(legend_headers) < 20:
                        legend_headers.append(txt)
            elif t in ("LEADER", "MLEADER", "MULTILEADER"):
                leader_count += 1
                asz = float(src_doc.header.get("$DIMASZ", 0.0) or 0.0)
                if asz > 0:
                    leader_arrow_sizes.append(asz)

        importer = Importer(src_doc, target_doc)
        blocks_to_import: list[str] = []
        for blk in src_doc.blocks:
            bname = str(blk.name)
            if bname.startswith("*") or bname.startswith("_"):
                continue
            prim_count, bbox = _block_stats(blk)
            if prim_count == 0:
                continue
            role = classify_block_role(bname)
            disc = file_disc if file_disc != "general" else "other"
            if role in ("smoke_detector", "heat_detector", "beam_detector", "sprinkler_head", "mcp", "extinguisher", "exit_sign"):
                disc = "fire"
            elif role in ("light_fixture_600", "light_downlight", "light_industrial", "switch_1gang", "conduit_junction", "db_panel", "solar_pv_panel"):
                disc = "electrical"
            elif role in ("wc_fixture", "wash_basin", "floor_trap", "plumbing_riser"):
                disc = "plumbing"
            elif role in ("supply_diffuser", "return_grille", "fire_damper", "jet_fan", "ahu_unit", "pressurization_fan", "exhaust_fan"):
                disc = "hvac"

            export_name = bname
            if export_name not in target_doc.blocks:
                blocks_to_import.append(bname)
            elif any(x["name"] == export_name and x["source_file"] == "consultancy_baseline_olympia_guindy" for x in baseline_catalog):
                try:
                    target_doc.blocks.delete_block(export_name, safe=False)
                    blocks_to_import.append(bname)
                except Exception:
                    pass

            extracted_blocks.append({
                "name": export_name,
                "role": role,
                "discipline": disc,
                "primitive_count": prim_count,
                "bbox": bbox,
                "source_file": dxf_file.name,
            })
            if role != "other":
                block_role_map[role] = export_name

        if blocks_to_import:
            importer.import_blocks(blocks_to_import)
            importer.finalize()

    for pdf_file in pdf_files:
        ref_filenames.append(pdf_file.name)
        summary = extract_pdf_style_summary(pdf_file)
        pdf_summaries.append(summary)
        for tok in summary["sample_tokens"]:
            for tk, pat in _TAG_FORMAT_PATTERNS:
                if pat.search(tok) and tok not in tag_examples[tk] and len(tag_examples[tk]) < 8:
                    tag_examples[tk].append(tok[:80])
            if _LEGEND_HEADER_RE.search(tok) and len(tok) <= 45 and tok not in legend_headers and len(legend_headers) < 20:
                legend_headers.append(tok)

    target_doc.saveas(str(blocks_path))

    median_heights = {
        disc: round(statistics.median(vals), 4)
        for disc, vals in heights_by_disc.items()
        if vals
    }

    if dxf_files and pdf_files:
        source_mode = "mixed_dxf_pdf_references"
    elif dxf_files:
        source_mode = "extracted_from_references"
    else:
        source_mode = "extracted_from_pdf_references"

    profile: dict[str, Any] = {
        "schema_version": "1.1",
        "source_mode": source_mode,
        "reference_files": ref_filenames,
        "pdf_style_summaries": pdf_summaries,
        "blocks_library_dxf": str(blocks_path),
        "hvac_standards": OLYMPIA_HVAC_STANDARDS,
        "consultancy_conventions": ATE_CONSULTANCY_CONVENTIONS,
        "layers_by_discipline": layers_by_discipline,
        "blocks": extracted_blocks + baseline_catalog,
        "extracted_block_count": len(extracted_blocks),
        "block_role_map": block_role_map,
        "annotations": {
            "text_styles": sorted(text_styles) or ["STANDARD"],
            "extracted_median_text_heights": median_heights,
            "text_heights_m": {
                "room_label": 0.28,
                "duct_tag": 0.20,
                "device_tag": 0.13,
                "pipe_tag": 0.16,
                "legend_title": 0.42,
                "legend_header": 0.26,
                "legend_item": 0.18,
            },
            "tag_format_examples": {k: v for k, v in tag_examples.items() if v},
            "leader_style": {
                "has_leaders": leader_count > 0,
                "leader_entity_count": leader_count,
                "arrow_size_m": round(statistics.median(leader_arrow_sizes), 4) if leader_arrow_sizes else 0.15,
            },
            "legend_conventions": {
                "placement": "right_of_floor_plate",
                "columns": ["Symbol", "Code / Tag", "Layer", "Description"],
                "pipe_legend_diameters_mm": [25, 32, 40, 50, 65, 80, 100, 150],
                "detected_headers": legend_headers or ["LEGEND", "PIPE LEGEND", "SYMBOLS"],
            },
        },
    }
    profile_path.write_text(json.dumps(profile, indent=2), encoding="utf-8")
    return profile_path, blocks_path


def load_reference_profile(path: str | Path | None) -> dict[str, Any] | None:
    """Load a JSON reference profile exported by `extract_reference_standards`."""
    if path is None:
        return None
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Reference style profile not found: {p}")
    return json.loads(p.read_text(encoding="utf-8"))
