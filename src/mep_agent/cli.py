"""Command-line interface for MEP Design AI (`mep-agent`)."""

from __future__ import annotations

import json
from pathlib import Path
import click

from mep_agent.ingestion import ingest_drawing, inspect_dxf
from mep_agent.models import Discipline
from mep_agent.pipeline import run_mep_pipeline
from mep_agent.router import classify_scope
from mep_agent.sample_generator import generate_sample_dxf, generate_sample_pdf


@click.group()
def main() -> None:
    """Autonomous deterministic MEP Design Automation Engine."""


@main.command()
@click.argument("input_drawing", type=click.Path(exists=True, path_type=Path))
@click.option("-o", "--output-dir", type=click.Path(path_type=Path), default=Path("outputs"), show_default=True)
@click.option(
    "-d", "--discipline",
    type=click.Choice(["hvac", "fire", "electrical", "plumbing"], case_sensitive=False),
    multiple=True,
    help="Restrict to specific discipline(s). Omit to auto-classify from drawing.",
)
@click.option("--pdf-scale", type=float, default=None, help="Override PDF scale (meters per PDF point).")
@click.option("--layer-map", type=click.Path(exists=True, path_type=Path), default=None, help="Optional JSON layer-mapping config for custom DXF layer names.")
@click.option("--units", type=click.Choice(["m", "mm", "cm", "ft", "in"], case_sensitive=False), default=None, help="Override DXF drawing units if $INSUNITS is unset or wrong.")
@click.option("--matlab", is_flag=True, help="Also export a standalone MATLAB (.m) layout script.")
@click.option("--floor-to-floor", type=float, default=4.2, show_default=True, help="Default floor-to-floor height (m).")
@click.option("--beam-depth", type=float, default=0.45, show_default=True, help="Default structural beam depth (m).")
@click.option("--slab-thickness", type=float, default=0.20, show_default=True, help="Default slab thickness (m).")
@click.option("--ceiling-height", type=float, default=3.0, show_default=True, help="Default false ceiling height (m).")
def run(
    input_drawing: Path,
    output_dir: Path,
    discipline: tuple[str, ...],
    pdf_scale: float | None,
    layer_map: Path | None,
    units: str | None,
    matlab: bool,
    floor_to_floor: float,
    beam_depth: float,
    slab_thickness: float,
    ceiling_height: float,
) -> None:
    """Ingest a DXF or PDF floor plan and generate layered DXF, CSV/JSON schedules, and QA/QC log."""
    selected = [Discipline(d.lower()) for d in discipline] if discipline else None
    design, artifacts = run_mep_pipeline(
        input_path=input_drawing,
        output_dir=output_dir,
        disciplines=selected,
        pdf_scale_m_per_pt=pdf_scale,
        export_matlab=matlab,
        default_floor_to_floor_m=floor_to_floor,
        default_beam_depth_m=beam_depth,
        default_slab_thickness_m=slab_thickness,
        default_ceiling_height_m=ceiling_height,
        layer_map_path=layer_map,
        units_override=units,
    )

    report = design.validation
    assert report is not None
    click.echo(f"Processed: {input_drawing} ({len(design.spatial_model.rooms)} rooms, {len(design.spatial_model.columns)} columns)")
    click.echo(f"Disciplines: {', '.join(d.value for d in design.routing.selected_disciplines)}")
    click.echo(f"Equipment rows: {len(design.equipment_schedule)}")
    click.echo(
        f"QA/QC: {'PASS' if report.passed else 'FAIL'} "
        f"({report.total_checks_run} checks | {report.error_count} errors, {report.warning_count} warnings)"
    )
    click.echo("Generated artifacts:")
    for key, path in artifacts.items():
        click.echo(f"  - {key}: {path}")


@main.command()
@click.argument("input_drawing", type=click.Path(exists=True, path_type=Path))
@click.option("--pdf-scale", type=float, default=None, help="Override PDF scale (meters per PDF point).")
@click.option("--layer-map", type=click.Path(exists=True, path_type=Path), default=None, help="Optional JSON layer-mapping config for custom DXF layer names.")
@click.option("--units", type=click.Choice(["m", "mm", "cm", "ft", "in"], case_sensitive=False), default=None, help="Override DXF drawing units.")
def classify(input_drawing: Path, pdf_scale: float | None, layer_map: Path | None, units: str | None) -> None:
    """Parse a DXF/PDF drawing and print detected spatial features and discipline routing."""
    spatial = ingest_drawing(
        input_drawing,
        pdf_scale_m_per_pt=pdf_scale,
        layer_map_path=layer_map,
        units_override=units,
    )
    routing = classify_scope(spatial)
    click.echo(json.dumps(routing.model_dump(mode="json"), indent=2))


@main.command()
@click.argument("input_dxf", type=click.Path(exists=True, path_type=Path))
@click.option("--units", type=click.Choice(["m", "mm", "cm", "ft", "in"], case_sensitive=False), default=None, help="Override DXF drawing units.")
def inspect(input_dxf: Path, units: str | None) -> None:
    """Audit a DXF drawing's $INSUNITS, metric span, layer table, entity counts, and sample text."""
    summary = inspect_dxf(input_dxf, units_override=units)
    click.echo(json.dumps(summary, indent=2))


@main.command()
@click.option("-o", "--output-dir", type=click.Path(path_type=Path), default=Path("samples"), show_default=True)
def sample(output_dir: Path) -> None:
    """Generate realistic sample DXF and PDF architectural floor plans."""
    dxf_path = generate_sample_dxf(output_dir / "sample_floor_plan.dxf")
    pdf_path = generate_sample_pdf(output_dir / "sample_floor_plan.pdf")
    click.echo(f"Generated sample DXF: {dxf_path}")
    click.echo(f"Generated sample PDF: {pdf_path}")


if __name__ == "__main__":
    main()
