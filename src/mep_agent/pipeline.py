"""End-to-end MEP Design Agent orchestration pipeline."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from mep_agent.disciplines.electrical import run_electrical
from mep_agent.disciplines.fire_safety import run_fire_safety
from mep_agent.disciplines.hvac import run_hvac
from mep_agent.disciplines.plumbing import run_plumbing
from mep_agent.drafting.dxf_writer import write_mep_dxf
from mep_agent.drafting.matlab_writer import write_matlab_script
from mep_agent.exporters import (
    export_equipment_csv,
    export_equipment_json,
    export_validation_json,
    export_validation_markdown,
)
from mep_agent.ingestion import ingest_drawing
from mep_agent.models import Discipline, DisciplineResult, MEPDesignOutput, SpatialModel
from mep_agent.qaqc.validator import run_qaqc
from mep_agent.router import classify_scope


_DISCIPLINE_RUNNERS: dict[Discipline, Callable[[SpatialModel], DisciplineResult]] = {
    Discipline.HVAC: run_hvac,
    Discipline.FIRE: run_fire_safety,
    Discipline.ELECTRICAL: run_electrical,
    Discipline.PLUMBING: run_plumbing,
}


def run_mep_pipeline(
    input_path: str | Path,
    output_dir: str | Path = "outputs",
    disciplines: list[Discipline] | None = None,
    pdf_scale_m_per_pt: float | None = None,
    export_matlab: bool = False,
    default_floor_to_floor_m: float = 4.2,
    default_beam_depth_m: float = 0.45,
    default_slab_thickness_m: float = 0.2,
    default_ceiling_height_m: float = 3.0,
    layer_map_path: str | Path | None = None,
    units_override: str | None = None,
) -> tuple[MEPDesignOutput, dict[str, Path]]:
    """Run Ingestion -> Scope Classification -> Deterministic Rules -> QA/QC -> Exports."""
    in_path = Path(input_path)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = in_path.stem

    # 1. Ingest architectural floor plan
    spatial = ingest_drawing(
        in_path,
        pdf_scale_m_per_pt=pdf_scale_m_per_pt,
        default_floor_to_floor_m=default_floor_to_floor_m,
        default_beam_depth_m=default_beam_depth_m,
        default_slab_thickness_m=default_slab_thickness_m,
        default_ceiling_height_m=default_ceiling_height_m,
        layer_map_path=layer_map_path,
        units_override=units_override,
    )

    # 2. Scope classification & routing
    routing = classify_scope(spatial, requested=disciplines)

    # 3. Execute deterministic engines (HVAC & Plumbing first so Electrical can size HVAC-MCC & ESS-FS-PNL)
    results: dict[Discipline, DisciplineResult] = {}
    equipment_schedule = []
    exec_order = [d for d in routing.selected_disciplines if d != Discipline.ELECTRICAL]
    if Discipline.ELECTRICAL in routing.selected_disciplines:
        exec_order.append(Discipline.ELECTRICAL)

    for disc in exec_order:
        if disc == Discipline.ELECTRICAL:
            hvac_eq = results[Discipline.HVAC].equipment if Discipline.HVAC in results else []
            plumb_eq = results[Discipline.PLUMBING].equipment if Discipline.PLUMBING in results else []
            res = run_electrical(spatial, hvac_equipment=hvac_eq, plumbing_equipment=plumb_eq)
        else:
            res = _DISCIPLINE_RUNNERS[disc](spatial)
        results[disc] = res
        equipment_schedule.extend(res.equipment)

    # Restore canonical routing order in results dict
    results = {d: results[d] for d in routing.selected_disciplines if d in results}

    design = MEPDesignOutput(
        spatial_model=spatial,
        routing=routing,
        results=results,
        equipment_schedule=equipment_schedule,
    )

    # 4. Automated QA/QC verification loop
    design.validation = run_qaqc(design)

    # 5. Export deliverables
    artifacts: dict[str, Path] = {}
    artifacts["dxf"] = write_mep_dxf(design, out_dir / f"{stem}_mep.dxf")
    artifacts["equipment_csv"] = export_equipment_csv(design, out_dir / f"{stem}_schedule.csv")
    artifacts["equipment_json"] = export_equipment_json(design, out_dir / f"{stem}_schedule.json")
    artifacts["validation_json"] = export_validation_json(design.validation, out_dir / f"{stem}_validation.json")
    artifacts["validation_md"] = export_validation_markdown(design.validation, out_dir / f"{stem}_validation.md")
    if export_matlab:
        artifacts["matlab"] = write_matlab_script(design, out_dir / f"{stem}_layout.m")

    return design, artifacts
