"""Distinct reusable DXF block definitions for all MEP symbols."""

from __future__ import annotations

import ezdxf


def register_mep_blocks(doc: ezdxf.document.Drawing) -> None:
    """Create distinct geometric blocks (in metric units) for every MEP device."""

    def new_blk(name: str):
        if name in doc.blocks:
            return None
        return doc.blocks.new(name=name)

    # Supply diffuser: square with diagonal cross arrows
    if b := new_blk("SUPPLY_DIFFUSER"):
        b.add_lwpolyline([(-0.3, -0.3), (0.3, -0.3), (0.3, 0.3), (-0.3, 0.3)], close=True)
        b.add_line((-0.3, -0.3), (0.3, 0.3))
        b.add_line((-0.3, 0.3), (0.3, -0.3))
        b.add_lwpolyline([(-0.18, -0.18), (0.18, -0.18), (0.18, 0.18), (-0.18, 0.18)], close=True)

    # Return grille: rectangle with diagonal slash
    if b := new_blk("RETURN_GRILLE"):
        b.add_lwpolyline([(-0.3, -0.3), (0.3, -0.3), (0.3, 0.3), (-0.3, 0.3)], close=True)
        b.add_line((-0.3, -0.3), (0.3, 0.3))
        for y in (-0.15, 0.0, 0.15):
            b.add_line((-0.25, y), (0.25, y))

    # Motorized Fire Damper (MFD): bowtie/rectangle with 'M' actuator circle
    if b := new_blk("MOTORIZED_FIRE_DAMPER"):
        b.add_lwpolyline([(-0.28, -0.22), (0.28, -0.22), (0.28, 0.22), (-0.28, 0.22)], close=True)
        b.add_line((-0.28, -0.22), (0.28, 0.22))
        b.add_line((-0.28, 0.22), (0.28, -0.22))
        b.add_circle((0.0, 0.34), radius=0.12)

    # Basement Jet Fan: cylindrical housing + directional chevron
    if b := new_blk("JET_FAN"):
        b.add_lwpolyline([(-0.55, -0.22), (0.55, -0.22), (0.55, 0.22), (-0.55, 0.22)], close=True)
        b.add_line((-0.3, 0.0), (0.35, 0.0))
        b.add_lwpolyline([(0.15, 0.14), (0.38, 0.0), (0.15, -0.14)], close=False)

    # AHU Unit
    if b := new_blk("AHU_UNIT"):
        b.add_lwpolyline([(-1.2, -0.7), (1.2, -0.7), (1.2, 0.7), (-1.2, 0.7)], close=True)
        b.add_line((-1.2, -0.7), (1.2, 0.7))
        b.add_circle((0.5, 0.0), radius=0.35)

    # Staircase Pressurization Fan
    if b := new_blk("PRESSURIZATION_FAN"):
        b.add_circle((0.0, 0.0), radius=0.4)
        b.add_lwpolyline([(-0.28, -0.28), (0.28, 0.0), (-0.28, 0.28)], close=True)

    # Smoke Detector: circle with 'S' dot
    if b := new_blk("SMOKE_DETECTOR"):
        b.add_circle((0.0, 0.0), radius=0.22)
        b.add_circle((0.0, 0.0), radius=0.06)

    # Heat Detector: circle with cross
    if b := new_blk("HEAT_DETECTOR"):
        b.add_circle((0.0, 0.0), radius=0.22)
        b.add_line((-0.16, 0.0), (0.16, 0.0))
        b.add_line((0.0, -0.16), (0.0, 0.16))

    # Optical Beam Detector (double-height lobby)
    if b := new_blk("BEAM_DETECTOR"):
        b.add_lwpolyline([(-0.35, -0.18), (0.35, -0.18), (0.35, 0.18), (-0.35, 0.18)], close=True)
        b.add_circle((0.0, 0.0), radius=0.1)

    # Sprinkler Head: small circle with outer crosshairs
    if b := new_blk("SPRINKLER_HEAD"):
        b.add_circle((0.0, 0.0), radius=0.16)
        b.add_line((-0.24, 0.0), (0.24, 0.0))
        b.add_line((0.0, -0.24), (0.0, 0.24))

    # Manual Call Point (MCP): square with inner circle
    if b := new_blk("MCP"):
        b.add_lwpolyline([(-0.22, -0.22), (0.22, -0.22), (0.22, 0.22), (-0.22, 0.22)], close=True)
        b.add_circle((0.0, 0.0), radius=0.12)

    # Fire Extinguisher: triangle symbol
    if b := new_blk("EXTINGUISHER"):
        b.add_lwpolyline([(0.0, 0.28), (-0.25, -0.2), (0.25, -0.2)], close=True)

    # Emergency Exit Sign
    if b := new_blk("EXIT_SIGN"):
        b.add_lwpolyline([(-0.4, -0.16), (0.4, -0.16), (0.4, 0.16), (-0.4, 0.16)], close=True)
        b.add_line((-0.2, 0.0), (0.22, 0.0))
        b.add_lwpolyline([(0.08, 0.09), (0.22, 0.0), (0.08, -0.09)], close=False)

    # Electrical DB Panel
    if b := new_blk("DB_PANEL"):
        b.add_lwpolyline([(-0.5, -0.25), (0.5, -0.25), (0.5, 0.25), (-0.5, 0.25)], close=True)
        b.add_lwpolyline([(-0.5, -0.25), (0.5, 0.25), (0.5, -0.25)], close=True)

    # Solar PV Panel (2.28 m x 1.13 m)
    if b := new_blk("SOLAR_PV_PANEL"):
        hw, hh = 1.14, 0.565
        b.add_lwpolyline([(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)], close=True)
        b.add_line((-hw, 0.0), (hw, 0.0))
        b.add_line((0.0, -hh), (0.0, hh))
        b.add_line((-hw / 2.0, -hh), (-hw / 2.0, hh))
        b.add_line((hw / 2.0, -hh), (hw / 2.0, hh))

    # Plumbing Riser
    if b := new_blk("PLUMBING_RISER"):
        b.add_circle((0.0, 0.0), radius=0.28)
        b.add_circle((0.0, 0.0), radius=0.14)
        b.add_line((-0.34, 0.0), (0.34, 0.0))

    # Floor Trap
    if b := new_blk("FLOOR_TRAP"):
        b.add_lwpolyline([(-0.18, -0.18), (0.18, -0.18), (0.18, 0.18), (-0.18, 0.18)], close=True)
        b.add_circle((0.0, 0.0), radius=0.1)

    # Local Exhaust Fan
    if b := new_blk("EXHAUST_FAN"):
        b.add_circle((0.0, 0.0), radius=0.28)
        b.add_line((-0.2, -0.2), (0.2, 0.2))
        b.add_line((-0.2, 0.2), (0.2, -0.2))

    # Lighting fixtures & switches
    if b := new_blk("LIGHT_FIXTURE_600"):
        b.add_lwpolyline([(-0.30, -0.30), (0.30, -0.30), (0.30, 0.30), (-0.30, 0.30)], close=True)
        b.add_lwpolyline([(-0.22, -0.22), (0.22, -0.22), (0.22, 0.22), (-0.22, 0.22)], close=True)
        b.add_line((-0.30, -0.30), (0.30, 0.30))

    if b := new_blk("LIGHT_DOWNLIGHT"):
        b.add_circle((0.0, 0.0), radius=0.18)
        b.add_circle((0.0, 0.0), radius=0.10)
        b.add_line((-0.18, 0.0), (0.18, 0.0))
        b.add_line((0.0, -0.18), (0.0, 0.18))

    if b := new_blk("LIGHT_INDUSTRIAL"):
        b.add_lwpolyline([(-0.60, -0.10), (0.60, -0.10), (0.60, 0.10), (-0.60, 0.10)], close=True)
        b.add_line((-0.60, 0.0), (0.60, 0.0))

    if b := new_blk("SWITCH_1GANG"):
        b.add_circle((0.0, 0.0), radius=0.13)
        b.add_line((0.09, 0.09), (0.24, 0.24))

    if b := new_blk("CONDUIT_JUNCTION"):
        b.add_circle((0.0, 0.0), radius=0.12)
        b.add_line((-0.15, -0.15), (0.15, 0.15))

    # PHE Fixtures
    if b := new_blk("WC_FIXTURE"):
        b.add_lwpolyline([(-0.22, 0.16), (0.22, 0.16), (0.22, 0.34), (-0.22, 0.34)], close=True)
        b.add_lwpolyline([(-0.18, 0.16), (-0.18, -0.14), (0.0, -0.28), (0.18, -0.14), (0.18, 0.16)], close=True)

    if b := new_blk("WASH_BASIN"):
        b.add_lwpolyline([(-0.26, -0.18), (0.26, -0.18), (0.26, 0.18), (-0.26, 0.18)], close=True)
        b.add_circle((0.0, -0.02), radius=0.10)
