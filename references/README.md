# Reference Drawings (`references/`)

Place your consultancy ASCII `.dxf` reference drawings in this folder so `mep-agent extract-standards` can extract their real layer tables, ACI colors, linetypes, lineweights, CAD `BLOCK` definitions, text heights, tag formats, and legend conventions:

- **Electrical / Lighting**: `references/INNOVACX_7th_LIGHTING_LAYOUT_R1.dxf`
- **Plumbing / PHE**: `references/03_NVA_FORUM_PHE_LAYOUT.dxf`
- **Fire & Safety**: `references/ATE_PES_HOTEL_4TH_FLOOR_FIRE_LAYOUT.dxf`
- **HVAC** *(optional DXF)*: Olympia Guindy HVAC standards (`400 mm` max duct depth, `AHU`/`TFA`/`TEF` zoning, basement jet fans, `50 Pa` pressurization) are already encoded in `standards/reference_profile.json`.

Then run:

```bash
mep-agent extract-standards -r references -o standards
mep-agent run <your_floor_plan.dxf> --scopes all --style standards/reference_profile.json -o outputs
```
