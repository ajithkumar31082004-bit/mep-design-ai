"""Strict CAD layer taxonomy (color, linetype, lineweight) for MEP DXF drafting."""

from __future__ import annotations

from dataclasses import dataclass
import ezdxf


@dataclass(frozen=True)
class LayerSpec:
    name: str
    color: int          # AutoCAD Color Index (ACI)
    linetype: str = "CONTINUOUS"
    lineweight: int = 25  # 1/100 mm
    description: str = ""


MEP_LAYERS: tuple[LayerSpec, ...] = (
    # Architectural & Structural reference layers
    LayerSpec("A-FLOR-OUTL", 7, "CONTINUOUS", 35, "Floor plate boundary"),
    LayerSpec("A-ROOM", 8, "CONTINUOUS", 18, "Room boundaries"),
    LayerSpec("A-WALL", 252, "CONTINUOUS", 30, "Architectural walls"),
    LayerSpec("A-ANNO-TEXT", 7, "CONTINUOUS", 15, "Room labels & annotations"),
    LayerSpec("S-COLS", 9, "CONTINUOUS", 35, "Structural columns"),

    # HVAC layers
    LayerSpec("M-HVAC-SUPD", 4, "CONTINUOUS", 30, "Supply air ducts & diffusers (Cyan)"),
    LayerSpec("M-HVAC-RETD", 6, "DASHED", 25, "Return air ducts & grilles (Magenta)"),
    LayerSpec("M-HVAC-TFA", 3, "CENTER", 25, "Treated fresh air (TFA) lines (Green)"),
    LayerSpec("M-HVAC-MFD", 1, "CONTINUOUS", 35, "Motorized fire dampers (Red)"),
    LayerSpec("M-HVAC-JETF", 30, "CONTINUOUS", 30, "Basement jet fans (Orange)"),
    LayerSpec("M-HVAC-PRES", 5, "CONTINUOUS", 30, "Staircase pressurization (Blue)"),
    LayerSpec("M-HVAC-EQUP", 140, "CONTINUOUS", 35, "AHU & HVAC equipment"),
    LayerSpec("M-HVAC-ANNO", 4, "CONTINUOUS", 13, "HVAC duct & diffuser tags"),

    # Exhaust layers
    LayerSpec("M-EXH-DUCT", 32, "DASHED", 25, "Local exhaust ducts"),
    LayerSpec("M-EXH-FAN", 32, "CONTINUOUS", 30, "Local exhaust fans (STP/EV/Pump/Toilet)"),

    # Fire & Life Safety layers
    LayerSpec("F-FA-DET", 1, "CONTINUOUS", 20, "IS 2189 smoke/heat/beam detectors"),
    LayerSpec("F-FA-MCP", 1, "CONTINUOUS", 25, "Manual call points (<= 30 m)"),
    LayerSpec("F-SPRK-HEAD", 12, "CONTINUOUS", 20, "IS 15105 sprinkler heads"),
    LayerSpec("F-EXTG", 20, "CONTINUOUS", 25, "IS 2190 fire extinguishers"),
    LayerSpec("F-EXIT-SIGN", 3, "CONTINUOUS", 25, "Emergency exit signage"),
    LayerSpec("F-ANNO", 1, "CONTINUOUS", 13, "Fire & safety tags"),

    # Electrical & Solar PV layers
    LayerSpec("E-POWR-PNL", 2, "CONTINUOUS", 35, "Main distribution boards & panels"),
    LayerSpec("E-CABLE-TRAY", 40, "DASHED", 30, "Cable tray routing"),
    LayerSpec("E-SOLAR-PV", 5, "CONTINUOUS", 25, "Terrace Solar PV array modules"),
    LayerSpec("E-SOLAR-EXCL", 1, "DASHED", 30, "1/3 Terrace Solar PV exclusion zone"),
    LayerSpec("E-ANNO", 2, "CONTINUOUS", 13, "Electrical & PV tags"),

    # Plumbing layers
    LayerSpec("P-RISER", 5, "CONTINUOUS", 35, "Plumbing vertical risers"),
    LayerSpec("P-DOMW-PIPE", 150, "CONTINUOUS", 25, "Domestic water supply piping"),
    LayerSpec("P-SANR-PIPE", 94, "DASHED", 25, "Sanitary drainage piping"),
    LayerSpec("P-SANR-FIXT", 94, "CONTINUOUS", 20, "Floor traps & sanitary fixtures"),
    LayerSpec("P-ANNO", 150, "CONTINUOUS", 13, "Plumbing tags"),
)


def ensure_linetypes_and_layers(doc: ezdxf.document.Drawing) -> None:
    """Register required linetypes and strict MEP layers into a DXF document."""
    if "DASHED" not in doc.linetypes:
        doc.linetypes.add("DASHED", pattern=[0.6, 0.4, -0.2])
    if "CENTER" not in doc.linetypes:
        doc.linetypes.add("CENTER", pattern=[1.2, 0.7, -0.15, 0.15, -0.15])

    for spec in MEP_LAYERS:
        if spec.name not in doc.layers:
            doc.layers.add(
                name=spec.name,
                color=spec.color,
                linetype=spec.linetype,
                lineweight=spec.lineweight,
            )
