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
    LayerSpec("F-SPRK-PIPE", 1, "CENTER", 30, "IS 15105 sprinkler mains & branches"),
    LayerSpec("F-EXTG", 20, "CONTINUOUS", 25, "IS 2190 fire extinguishers"),
    LayerSpec("F-EXIT-SIGN", 3, "CONTINUOUS", 25, "Emergency exit signage"),
    LayerSpec("F-ANNO", 1, "CONTINUOUS", 13, "Fire & safety tags"),

    # Electrical, Lighting & Solar PV layers
    LayerSpec("E-LTG-FIXT", 2, "CONTINUOUS", 20, "LED lighting fixtures (lumen method)"),
    LayerSpec("E-LTG-SWCH", 30, "CONTINUOUS", 18, "Lighting switches & sensors"),
    LayerSpec("E-LTG-CIRC", 3, "DASHED", 15, "Lighting circuit conduit loops"),
    LayerSpec("E-POWR-PNL", 2, "CONTINUOUS", 35, "Main distribution boards, HVAC-MCC & ESS-FS-PNL"),
    LayerSpec("E-CABLE-TRAY", 40, "DASHED", 30, "Cable tray routing"),
    LayerSpec("E-SOLAR-PV", 5, "CONTINUOUS", 25, "Terrace Solar PV array modules"),
    LayerSpec("E-SOLAR-EXCL", 1, "DASHED", 30, "1/3 Terrace Solar PV exclusion zone"),
    LayerSpec("E-ANNO", 2, "CONTINUOUS", 13, "Electrical & lighting tags"),

    # Plumbing / PHE layers
    LayerSpec("P-RISER", 5, "CONTINUOUS", 35, "Plumbing vertical risers (PL-SH)"),
    LayerSpec("P-DOMW-PIPE", 150, "CONTINUOUS", 25, "Domestic cold water (CW) piping"),
    LayerSpec("P-DOMW-HW", 10, "CENTER", 25, "Domestic hot water (HW) piping"),
    LayerSpec("P-FLSH-PIPE", 130, "DASHED", 25, "Treated flushing water piping"),
    LayerSpec("P-SANR-PIPE", 94, "DASHED", 25, "Soil & waste drainage piping with slope"),
    LayerSpec("P-RAIN-PIPE", 140, "CENTER", 25, "Rainwater down-take piping"),
    LayerSpec("P-SANR-FIXT", 94, "CONTINUOUS", 20, "Sanitary fixtures & floor traps"),
    LayerSpec("P-ANNO", 150, "CONTINUOUS", 13, "Plumbing / PHE tags"),
)


def ensure_linetypes_and_layers(
    doc: ezdxf.document.Drawing,
    reference_profile: dict | None = None,
) -> None:
    """Register required linetypes and strict MEP layers (with optional profile overrides)."""
    if "DASHED" not in doc.linetypes:
        doc.linetypes.add("DASHED", pattern=[0.6, 0.4, -0.2])
    if "CENTER" not in doc.linetypes:
        doc.linetypes.add("CENTER", pattern=[1.2, 0.7, -0.15, 0.15, -0.15])

    # Build lookup of overrides from reference profile
    overrides: dict[str, dict] = {}
    if reference_profile:
        for _disc, layer_dict in reference_profile.get("layers_by_discipline", {}).items():
            if isinstance(layer_dict, dict):
                for lname, meta in layer_dict.items():
                    if isinstance(meta, dict):
                        overrides[lname] = meta

    for spec in MEP_LAYERS:
        ov = overrides.get(spec.name, {})
        color = int(ov.get("color", spec.color))
        linetype = str(ov.get("linetype", spec.linetype))
        if linetype not in doc.linetypes:
            linetype = spec.linetype
        lineweight = int(ov.get("lineweight", spec.lineweight))
        if spec.name not in doc.layers:
            doc.layers.add(
                name=spec.name,
                color=color,
                linetype=linetype,
                lineweight=lineweight,
            )
        else:
            layer = doc.layers.get(spec.name)
            if ov and not spec.name.startswith(("A-", "S-")):
                layer.dxf.color = color
                layer.dxf.linetype = linetype

    # Also register any custom discipline layers from reference profile
    for lname, meta in overrides.items():
        if lname in doc.layers or lname.startswith("*"):
            continue
        lt = str(meta.get("linetype", "CONTINUOUS"))
        if lt not in doc.linetypes:
            lt = "CONTINUOUS"
        doc.layers.add(
            name=lname,
            color=int(meta.get("color", 7)),
            linetype=lt,
            lineweight=int(meta.get("lineweight", 25)),
        )
