"""Tests for QA/QC validator clash detection and end-to-end MEP pipeline."""

import csv
import json
from pathlib import Path
import ezdxf

from mep_agent.models import (
    Discipline,
    PlacedBlock,
    Point2D,
    RoomType,
    ValidationSeverity,
)
from mep_agent.pipeline import run_mep_pipeline
from mep_agent.qaqc.validator import run_qaqc
from mep_agent.sample_generator import generate_sample_dxf, generate_sample_pdf


def test_e2e_pipeline_dxf_outputs_and_layers(tmp_path: Path):
    dxf_in = generate_sample_dxf(tmp_path / "plan.dxf")
    out_dir = tmp_path / "outputs"
    design, artifacts = run_mep_pipeline(dxf_in, output_dir=out_dir, export_matlab=True)

    assert design.validation is not None
    assert design.validation.passed is True, [i.model_dump() for i in design.validation.issues if i.severity == ValidationSeverity.ERROR]
    assert design.validation.error_count == 0

    # Verify all required artifacts exist
    for key in ("dxf", "equipment_csv", "equipment_json", "validation_json", "validation_md", "matlab"):
        assert key in artifacts and artifacts[key].exists()

    # Verify output DXF layers & blocks
    doc = ezdxf.readfile(str(artifacts["dxf"]))
    layer_names = {l.dxf.name for l in doc.layers}
    for required_layer in (
        "M-HVAC-SUPD",
        "M-HVAC-RETD",
        "M-HVAC-TFA",
        "M-HVAC-MFD",
        "M-HVAC-JETF",
        "F-FA-DET",
        "F-FA-MCP",
        "F-SPRK-HEAD",
        "E-POWR-PNL",
        "E-CABLE-TRAY",
        "E-SOLAR-PV",
        "E-SOLAR-EXCL",
        "P-RISER",
        "M-EXH-FAN",
    ):
        assert required_layer in layer_names

    # Verify CSV and JSON schedules are populated
    with artifacts["equipment_csv"].open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) > 20
    data = json.loads(artifacts["equipment_json"].read_text(encoding="utf-8"))
    assert data["metrics_by_discipline"]["hvac"]["total_cooling_tr"] > 0
    assert data["metrics_by_discipline"]["electrical"]["solar_coverage_fraction"] <= (2.0 / 3.0) + 0.001
    assert len(data["electrical_panel_schedule"]) > 0


def test_e2e_pipeline_pdf(tmp_path: Path):
    pdf_in = generate_sample_pdf(tmp_path / "plan.pdf")
    out_dir = tmp_path / "outputs_pdf"
    design, artifacts = run_mep_pipeline(pdf_in, output_dir=out_dir)
    assert artifacts["dxf"].exists()
    assert design.validation is not None
    assert design.results[Discipline.HVAC].metrics["total_cooling_tr"] > 0


def test_validator_flags_injected_clashes(tmp_path: Path):
    dxf_in = generate_sample_dxf(tmp_path / "clash_plan.dxf")
    design, _ = run_mep_pipeline(dxf_in, output_dir=tmp_path / "out")

    # 1. Inject out-of-bounds diffuser
    design.results[Discipline.HVAC].blocks.append(
        PlacedBlock(
            id="BAD-OOB",
            discipline=Discipline.HVAC,
            block_name="SUPPLY_DIFFUSER",
            layer="M-HVAC-SUPD",
            position=Point2D(x=99.0, y=99.0),
        )
    )
    # 2. Inject column collision
    col = design.spatial_model.columns[0]
    design.results[Discipline.HVAC].blocks.append(
        PlacedBlock(
            id="BAD-COL",
            discipline=Discipline.HVAC,
            block_name="SUPPLY_DIFFUSER",
            layer="M-HVAC-SUPD",
            position=col.center,
        )
    )
    # 3. Inject velocity & ceiling void violations
    duct = design.results[Discipline.HVAC].ducts[0]
    duct.velocity_ms = 9.5
    duct.height_mm = 700
    duct.available_void_mm = 400.0
    # 4. Inject circuit overage
    ckt = design.results[Discipline.ELECTRICAL].circuits[0]
    ckt.load_ratio_pct = 115.0
    ckt.cable_ampacity_a = 15.0
    ckt.breaker_a = 63
    # 5. Remove mandatory STP exhaust fan & duct
    stp_room = next(r for r in design.spatial_model.rooms if r.room_type == RoomType.STP)
    design.results[Discipline.PLUMBING].blocks = [
        b for b in design.results[Discipline.PLUMBING].blocks
        if not (b.block_name == "EXHAUST_FAN" and b.room_id == stp_room.id)
    ]
    design.results[Discipline.PLUMBING].ducts = [
        d for d in design.results[Discipline.PLUMBING].ducts if d.room_id != stp_room.id
    ]
    # 6. Inject solar PV panel inside 1/3 excluded terrace zone
    terrace = next(r for r in design.spatial_model.rooms if r.room_type == RoomType.TERRACE)
    design.results[Discipline.ELECTRICAL].blocks.append(
        PlacedBlock(
            id="BAD-PV",
            discipline=Discipline.ELECTRICAL,
            block_name="SOLAR_PV_PANEL",
            layer="E-SOLAR-PV",
            room_id=terrace.id,
            position=Point2D(x=35.0, y=21.0),
        )
    )

    report = run_qaqc(design)
    assert report.passed is False
    rules = set(report.summary_by_rule.keys())
    assert "BND-001" in rules
    assert "CLASH-COL-001" in rules
    assert "HVAC-VEL-001" in rules
    assert "HVAC-VOID-001" in rules
    assert "ELEC-LOAD-001" in rules
    assert "ELEC-AMP-001" in rules
    assert "EXH-MISS-001" in rules
    assert "ELEC-PV-001" in rules


def test_hvac_mcc_and_essential_fs_panel_separation(tmp_path: Path):
    dxf_in = generate_sample_dxf(tmp_path / "mcc_plan.dxf")
    design, _ = run_mep_pipeline(dxf_in, output_dir=tmp_path / "out_mcc")

    elec = design.results[Discipline.ELECTRICAL]
    circuits = elec.circuits
    metrics = elec.metrics

    # Verify HVAC-MCC and ESS-FS-PNL blocks exist on E-POWR-PNL
    panel_ids = {b.id for b in elec.blocks if b.block_name == "DB_PANEL"}
    assert {"MDB-01", "HVAC-MCC", "ESS-FS-PNL"}.issubset(panel_ids)

    # Normal mechanical loads (AHU + exhaust fans) on HVAC-MCC with sub-metering & FA shutdown
    mcc_ckts = [c for c in circuits if c.panel_id == "HVAC-MCC"]
    assert len(mcc_ckts) == 5  # AHU-01 + 4 mandatory exhaust fans (Toilet, STP, Pump, EV)
    assert all(c.feeder_class == "hvac_normal" for c in mcc_ckts)
    assert all(c.fire_alarm_shutdown is True for c in mcc_ckts)
    assert all(c.sub_metered is True for c in mcc_ckts)

    # Exactly one sub-metered bulk incomer on MDB-01 feeding HVAC-MCC
    incomers = [c for c in circuits if c.panel_id == "MDB-01" and "HVAC-MCC" in c.load_type]
    assert len(incomers) == 1
    assert incomers[0].sub_metered is True
    assert incomers[0].fire_alarm_shutdown is True
    assert incomers[0].demand_kw == metrics["hvac_mcc_demand_kw"]

    # No double counting: MDB total demand = general room load + HVAC-MCC bulk incomer
    assert round(metrics["mdb_general_demand_kw"] + metrics["hvac_mcc_demand_kw"], 2) == metrics["demand_kw"]
    assert metrics["hvac_sub_metered"] is True

    # Life-safety mechanical fans (SPF + Jet Fans) on ESS-FS-PNL, excluded from FA shutdown
    ess_ckts = [c for c in circuits if c.panel_id == "ESS-FS-PNL"]
    assert len(ess_ckts) == 2  # SPF-006 + JF-GRP-008
    assert all(c.feeder_class == "essential_fire_survival" for c in ess_ckts)
    assert all(c.fire_alarm_shutdown is False for c in ess_ckts)
    assert all("Fire-Survival" in c.cable_spec for c in ess_ckts)
    assert metrics["essential_fs_kw"] == 5.2

    # Negative QA/QC test: wiring a life-safety fan to HVAC-MCC or dropping bulk incomer triggers errors
    ess_ckts[0].panel_id = "HVAC-MCC"
    ess_ckts[0].fire_alarm_shutdown = True
    incomers[0].sub_metered = False
    bad_report = run_qaqc(design)
    assert bad_report.passed is False
    assert "ELEC-FS-001" in bad_report.summary_by_rule
    assert "ELEC-MCC-001" in bad_report.summary_by_rule


def test_all_scope_reference_styled_pipeline_and_ceiling_clashes(tmp_path: Path):
    from mep_agent.models import LinearRun
    from mep_agent.standards import build_baseline_standards

    profile_path, blocks_path = build_baseline_standards(tmp_path / "standards")
    dxf_in = generate_sample_dxf(tmp_path / "plan.dxf")
    out_dir = tmp_path / "outputs"

    design, artifacts = run_mep_pipeline(
        dxf_in,
        output_dir=out_dir,
        disciplines=[Discipline.HVAC, Discipline.FIRE, Discipline.ELECTRICAL, Discipline.PLUMBING],
        style_profile_path=profile_path,
        blocks_library_path=blocks_path,
    )

    # Separate discipline DXFs + combined coordinated DXF
    for key in ("dxf_hvac", "dxf_fire", "dxf_electrical", "dxf_plumbing", "dxf_combined"):
        assert key in artifacts and artifacts[key].exists()

    # Olympia Guindy 400 mm max duct depth enforced on void-compliant supply/return ducts
    for duct in design.results[Discipline.HVAC].ducts:
        assert duct.height_mm <= 400

    # All-scope deterministic outputs populated
    assert design.results[Discipline.ELECTRICAL].metrics["lighting_fixtures"] > 10
    assert design.results[Discipline.ELECTRICAL].metrics["lighting_switches"] > 5
    assert design.results[Discipline.FIRE].metrics["sprinkler_mains"] > 0
    assert design.results[Discipline.PLUMBING].metrics["total_wsfu"] > 0
    assert design.results[Discipline.PLUMBING].metrics["total_dfu"] > 0

    # Combined DXF preserves input architectural base layers, has new layers, and renders G-LEGEND
    doc = ezdxf.readfile(str(artifacts["dxf_combined"]))
    layer_names = {l.dxf.name for l in doc.layers}
    for req_layer in ("A-FLOR-OUTL", "A-WALL", "S-COLS", "E-LTG-FIXT", "E-LTG-SWCH", "F-SPRK-PIPE", "P-DOMW-HW", "P-FLSH-PIPE", "P-RAIN-PIPE", "G-LEGEND"):
        assert req_layer in layer_names

    # Verify legend lies strictly outside the floor plate (x > 36 m)
    legend_texts = [e for e in doc.modelspace() if e.dxftype() == "TEXT" and e.dxf.layer == "G-LEGEND"]
    assert len(legend_texts) >= 5
    assert all(e.dxf.insert.x > 36.0 for e in legend_texts)

    # Inject a direct 3D cross-discipline ceiling clash (sprinkler main intersecting HVAC duct at same height)
    duct = design.results[Discipline.HVAC].ducts[0]
    design.results[Discipline.FIRE].linear_runs.append(
        LinearRun(
            id="BAD-CLASH-SPRK",
            discipline=Discipline.FIRE,
            service="sprinkler_main",
            layer="F-SPRK-PIPE",
            points=[
                Point2D(x=(duct.start.x + duct.end.x) / 2.0, y=duct.start.y - 2.0),
                Point2D(x=(duct.start.x + duct.end.x) / 2.0, y=duct.start.y + 2.0),
            ],
            elevation_mm=duct.elevation_mm,
            outer_width_mm=65.0,
            outer_height_mm=65.0,
        )
    )
    clash_report = run_qaqc(design)
    assert "CLASH-MEPC-001" in clash_report.summary_by_rule
    assert clash_report.passed is False


