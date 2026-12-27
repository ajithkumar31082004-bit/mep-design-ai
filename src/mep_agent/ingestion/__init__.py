"""Input parsing & spatial data ingestion for DXF and PDF architectural plans."""

from pathlib import Path
from mep_agent.models import SpatialModel
from mep_agent.ingestion.dxf_parser import inspect_dxf, parse_dxf
from mep_agent.ingestion.pdf_parser import parse_pdf


def ingest_drawing(
    path: str | Path,
    pdf_scale_m_per_pt: float | None = None,
    default_floor_to_floor_m: float = 4.2,
    default_beam_depth_m: float = 0.45,
    default_slab_thickness_m: float = 0.2,
    default_ceiling_height_m: float = 3.0,
    layer_map_path: str | Path | None = None,
    units_override: str | None = None,
) -> SpatialModel:
    """Dispatch drawing ingestion by file extension (DXF or PDF)."""
    p = Path(path)
    ext = p.suffix.lower()
    if ext == ".dxf":
        return parse_dxf(
            p,
            default_floor_to_floor_m=default_floor_to_floor_m,
            default_beam_depth_m=default_beam_depth_m,
            default_slab_thickness_m=default_slab_thickness_m,
            default_ceiling_height_m=default_ceiling_height_m,
            layer_map_path=layer_map_path,
            units_override=units_override,
        )
    if ext == ".pdf":
        return parse_pdf(
            p,
            scale_m_per_pt=pdf_scale_m_per_pt,
            default_floor_to_floor_m=default_floor_to_floor_m,
            default_beam_depth_m=default_beam_depth_m,
            default_slab_thickness_m=default_slab_thickness_m,
            default_ceiling_height_m=default_ceiling_height_m,
        )
    raise ValueError(f"Unsupported drawing format '{ext}'. Expected .dxf or .pdf")


__all__ = ["ingest_drawing", "inspect_dxf", "parse_dxf", "parse_pdf"]
