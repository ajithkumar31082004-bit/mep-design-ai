"""Unit tests for reference DXF standards extractor, block library, and baseline profile."""

from __future__ import annotations

import json
from pathlib import Path
import ezdxf

from mep_agent.standards import (
    build_baseline_standards,
    extract_reference_standards,
    load_reference_profile,
)


def _write_mock_ref_dxf(path: Path, layer_specs: list[tuple[str, int, str]], block_name: str, text_items: list[tuple[str, str, float]]) -> None:
    doc = ezdxf.new(dxfversion="R2018")
    doc.header["$INSUNITS"] = 6
    if "DASHED" not in doc.linetypes:
        doc.linetypes.add("DASHED", pattern=[0.6, 0.4, -0.2])
    for name, color, lt in layer_specs:
        doc.layers.add(name=name, color=color, linetype=lt, lineweight=30)

    blk = doc.blocks.new(name=block_name)
    blk.add_circle((0.0, 0.0), radius=0.25)
    blk.add_line((-0.25, 0.0), (0.25, 0.0))
    blk.add_line((0.0, -0.25), (0.0, 0.25))

    msp = doc.modelspace()
    msp.add_blockref(block_name, (2.0, 2.0), dxfattribs={"layer": layer_specs[0][0]})
    for layer_name, txt, h in text_items:
        msp.add_text(txt, dxfattribs={"layer": layer_name, "height": h, "insert": (4.0, 4.0)})
    doc.saveas(str(path))


def test_extract_reference_standards_from_three_disciplines(tmp_path: Path):
    ref_dir = tmp_path / "references"
    ref_dir.mkdir()
    std_dir = tmp_path / "standards"

    _write_mock_ref_dxf(
        ref_dir / "INNOVACX_7th_LIGHTING_LAYOUT_R1.dxf",
        [("E-LTG-PANEL", 2, "CONTINUOUS"), ("E-LTG-CONDUIT", 3, "DASHED")],
        "LED_600X600_REF",
        [("E-LTG-PANEL", "LEGEND", 0.35), ("E-LTG-PANEL", "CKT-01 36W LED", 0.18)],
    )
    _write_mock_ref_dxf(
        ref_dir / "03_NVA_FORUM_PHE_LAYOUT.dxf",
        [("P-DOMW-CW", 150, "CONTINUOUS"), ("P-SW-DRAIN", 94, "DASHED")],
        "WC_EWC_BLOCK",
        [("P-SW-DRAIN", "DN100 @ 1:60", 0.16)],
    )
    _write_mock_ref_dxf(
        ref_dir / "ATE_PES_HOTEL_4TH_FLOOR_FIRE_LAYOUT.dxf",
        [("F-SPRK-MAIN", 1, "CONTINUOUS"), ("F-FA-SMOKE", 12, "CONTINUOUS")],
        "SMOKE_DET_OSD",
        [("F-SPRK-MAIN", "SPR K-80", 0.15)],
    )

    profile_path, blocks_path = extract_reference_standards(ref_dir, std_dir)
    assert profile_path.exists()
    assert blocks_path.exists()

    profile = load_reference_profile(profile_path)
    assert profile is not None
    assert profile["source_mode"] == "extracted_from_references"
    assert len(profile["reference_files"]) == 3
    assert profile["hvac_standards"]["max_duct_depth_mm"] == 400

    # Verify extracted layers grouped by discipline with color & linetype preserved
    assert "E-LTG-PANEL" in profile["layers_by_discipline"]["electrical"]
    assert profile["layers_by_discipline"]["electrical"]["E-LTG-PANEL"]["color"] == 2
    assert "P-DOMW-CW" in profile["layers_by_discipline"]["plumbing"]
    assert "F-SPRK-MAIN" in profile["layers_by_discipline"]["fire"]

    # Verify real blocks imported into mep_blocks.dxf and mapped to canonical roles
    assert profile["block_role_map"]["light_fixture_600"] == "LED_600X600_REF"
    assert profile["block_role_map"]["wc_fixture"] == "WC_EWC_BLOCK"
    assert profile["block_role_map"]["smoke_detector"] == "SMOKE_DET_OSD"

    lib_doc = ezdxf.readfile(str(blocks_path))
    for blk_name in ("LED_600X600_REF", "WC_EWC_BLOCK", "SMOKE_DET_OSD"):
        assert blk_name in lib_doc.blocks
        assert len(list(lib_doc.blocks.get(blk_name))) >= 3

    # Verify annotation & legend extraction
    ann = profile["annotations"]
    assert "LEGEND" in ann["legend_conventions"]["detected_headers"]
    assert "pipe_dn_slope" in ann["tag_format_examples"]


def test_baseline_standards_generation(tmp_path: Path):
    profile_path, blocks_path = build_baseline_standards(tmp_path / "standards")
    data = json.loads(profile_path.read_text(encoding="utf-8"))
    assert data["source_mode"] == "consultancy_baseline_olympia_guindy"
    assert data["hvac_standards"]["max_duct_depth_mm"] == 400
    assert data["hvac_standards"]["zoning"] == ["AHU", "TFA", "TEF"]
    lib_doc = ezdxf.readfile(str(blocks_path))
    for required in ("LIGHT_FIXTURE_600", "SWITCH_1GANG", "WC_FIXTURE", "WASH_BASIN", "SMOKE_DETECTOR", "SPRINKLER_HEAD", "SUPPLY_DIFFUSER"):
        assert required in lib_doc.blocks
