# MEP Design AI

Autonomous, deterministic **Mechanical, Electrical, and Plumbing (MEP)** design automation engine built in Python.

Parses architectural floor plans (`DXF` or vector `PDF`), classifies scope automatically across **HVAC**, **Fire & Safety**, **Electrical & Solar PV**, and **Plumbing & Local Exhaust**, executes rigid code-backed engineering tables (Hybrid **IS / NBC 2016 + ASHRAE + NEC**), drafts layered `DXF` (and optional `MATLAB` `.m` plot scripts), exports `CSV`/`JSON` equipment schedules, and runs an automated QA/QC clash/code verification loop.

## Features

1. **Input Parsing & Ingestion (`DXF` & `PDF`)**
   - Extracts floor plate boundaries, room polygons, labels, walls, structural columns, double-height lobbies, staircases, lift cores, plumbing shafts, refuge floors, basements, STP, EV charging bays, pump rooms, and terraces.
   - Auto-detects DXF units (`$INSUNITS` or span heuristic) and PDF architectural scale (`SCALE 1:100`, etc.), normalizing geometry to meters.
   - Extracts inline ceiling/void overrides from labels (e.g., `CH=6.8m`, `F2F=8.0m`, `VOID=550mm`, `BEAM=450mm`).

2. **Scope Classification & Routing**
   - Deterministically routes drawings to HVAC, Fire & Safety, Electrical, and/or Plumbing based on detected space types (or explicit `-d` CLI flags).

3. **Deterministic Reference Tables (No Guesswork)**
   - **HVAC (`ashrae_hvac.py`)**: Cooling load density (`W/m²`, `TR`, `CFM`, `TFA`), Huebscher equal-friction rectangular duct sizing, strict ceiling void compliance (`duct_h + 2*insulation + hanger <= void`), AHU zoning, double-height lobby stratification/high-level relief, staircase pressurization (`50 Pa`), and basement jet fans (`6 ACH normal / 12 ACH fire mode`).
   - **Fire & Safety (`is_fire.py`)**: IS 2189 detector spacing (smoke, heat, optical beam for double-height), IS 15105 sprinkler hazard classes (`LH`, `OH1`, `OH2`, `OH3`, `HH`), Manual Call Points (`≤ 30 m` travel), IS 2190 fire extinguishers, and NBC 2016 exit signage.
   - **Electrical (`nec_electrical.py`)**: Power density & demand factors, automatic 3-phase balanced panel schedules, NEC Table 310.16 copper cable & breaker sizing, voltage drop check, cable tray routing, and Solar PV terrace coordination with mandatory **1/3 terrace exclusion**.
   - **Plumbing & Local Exhaust (`is_plumbing.py`)**: IS 1172 / IS 2065 water supply & IS 1742 drainage pipe sizing, riser routing, and mandatory local exhausts for STP, EV charging, pump room, toilet, and DG rooms.

4. **Automated CAD Drafting & Deliverables**
   - **Layered DXF (`R2018`)**: Strict AIA/IS layer separation (`M-HVAC-SUPD`, `M-HVAC-RETD`, `M-HVAC-TFA`, `M-HVAC-MFD`, `M-HVAC-JETF`, `F-FA-DET`, `F-FA-MCP`, `F-SPRK-HEAD`, `E-POWR-PNL`, `E-CABLE-TRAY`, `E-SOLAR-PV`, `E-SOLAR-EXCL`, `P-DOMW-PIPE`, `P-SANR-PIPE`, `M-EXH-FAN`, etc.), distinct reusable blocks, scaled double-line ducts, and deterministic text tags (e.g., `1750x400 / 6500 CFM`).
   - **Optional MATLAB Plot Script (`.m`)**: Generated via `--matlab`.
   - **Schedules**: `*_schedule.csv` and `*_schedule.json` (includes full electrical panel schedule).
   - **Validation Log**: `*_validation.json` and `*_validation.md`.

5. **Automated QA/QC & Backtesting**
   - Checks floor plate boundaries, structural column collisions, ceiling void compliance, duct velocity limits (`> 7.0 m/s` main), circuit breaker/ampacity/voltage-drop limits, missing mandatory local exhausts (`STP`, `EV`, `pump room`, `toilet`, `DG`), MCP `≤ 30 m` travel distance, detector/sprinkler presence, and solar PV 1/3 terrace exclusion.

## Quick Start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# 1. Extract drafting standards & CAD blocks from references/*.dxf
#    (falls back to consultancy baseline + Olympia Guindy HVAC standards if references/ is empty)
mep-agent extract-standards -r references -o standards

# 2. Generate sample DXF and PDF architectural floor plans
mep-agent sample -o samples

# 3. Audit an unfamiliar DXF's units, layers, span, and labels
mep-agent inspect samples/sample_floor_plan.dxf

# 4. Run full all-scope reference-styled MEP pipeline
#    Outputs separate *_hvac.dxf, *_fire.dxf, *_electrical.dxf, *_plumbing.dxf
#    plus *_mep_combined.dxf (preserving base layers + non-overlapping G-LEGEND),
#    CSV/JSON equipment schedules, validation logs, and optional MATLAB script.
mep-agent run samples/sample_floor_plan.dxf --scopes all --style standards/reference_profile.json -o outputs --matlab

# Restrict to specific scopes or pass custom layer-map / units override
mep-agent run olympia_t1_typical.dxf --scopes hvac,fire --layer-map my_layers.json --units m -o outputs_olympia
```

## Reference Standards & Panel Segregation
- **Standards Extractor (`src/mep_agent/standards/extractor.py`)**: Scans `references/` (`INNOVACX_7th_LIGHTING_LAYOUT_R1.dxf`, `03_NVA_FORUM_PHE_LAYOUT.dxf`, `ATE_PES_HOTEL_4TH_FLOOR_FIRE_LAYOUT.dxf`) to export `standards/reference_profile.json` and `standards/mep_blocks.dxf`.
- **HVAC (Olympia Guindy)**: `400 mm` max duct depth, `AHU`/`TFA`/`TEF` zoning, main ≤ `7.0 m/s`, branch ≤ `5.0 m/s`, basement jet fans (`6/12 ACH`), `50 Pa` staircase pressurization.
- **Electrical & Lighting**: Lumen-method LED layout (`IS 3646` / `ECBC 2017`), switches, conduit loops, `MDB-01` → sub-metered `HVAC-MCC` (fire-alarm shutdown), separate `ESS-FS-PNL` (`FS-2hr Cu`, no shutdown for SPF & fire-mode jet fans), Solar PV `1/3` terrace exclusion.
- **Plumbing / PHE (`IS 1172` / `IS 2065` / `IS 1742`)**: Domestic cold (`CW`), hot (`HW`), flushing (`FLSH`), soil/waste drainage (`SW/WW` with slope), rainwater (`RWP`), `WSFU`/`DFU` schedules, `PL-SH` vertical risers, and mandatory local exhausts (`TEF`/`EXF`).
- **QA/QC Cross-Discipline Clash Check (`CLASH-MEPC-001`)**: Checks 3D vertical plenum bands across HVAC ducts, cable trays, sprinkler mains, and PHE pipes alongside boundary, column, velocity, void, load, ampacity, `ELEC-FS-001`, `ELEC-MCC-001`, `ELEC-PV-001`, `EXH-MISS-001`, and `MCP <= 30 m`.

## Running Tests

```bash
pytest -v
```

## License

See repository metadata for license terms.
