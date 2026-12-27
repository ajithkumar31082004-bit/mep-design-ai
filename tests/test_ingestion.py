"""Tests for DXF and PDF ingestion, room classification, and scope routing."""

from pathlib import Path
from mep_agent.ingestion import ingest_drawing
from mep_agent.models import Discipline, RoomType
from mep_agent.router import classify_scope
from mep_agent.sample_generator import generate_sample_dxf, generate_sample_pdf


def test_dxf_ingestion_and_scope_classification(tmp_path: Path):
    dxf_path = generate_sample_dxf(tmp_path / "sample.dxf")
    spatial = ingest_drawing(dxf_path)

    assert spatial.source_format == "dxf"
    assert len(spatial.rooms) >= 15
    assert len(spatial.columns) == 10
    assert len(spatial.double_height_lobbies) == 1
    assert spatial.double_height_lobbies[0].ceiling_height_m == 6.8
    assert len(spatial.staircases) == 1
    assert len(spatial.lift_cores) == 1
    assert len(spatial.plumbing_shafts) == 1
    assert len(spatial.refuge_floors) == 1

    routing = classify_scope(spatial)
    assert set(routing.selected_disciplines) == {
        Discipline.HVAC,
        Discipline.FIRE,
        Discipline.ELECTRICAL,
        Discipline.PLUMBING,
    }


def test_pdf_ingestion_extracts_rooms_and_columns(tmp_path: Path):
    pdf_path = generate_sample_pdf(tmp_path / "sample.pdf")
    spatial = ingest_drawing(pdf_path)

    assert spatial.source_format == "pdf"
    assert len(spatial.rooms) >= 12
    assert len(spatial.columns) >= 8
    types = {r.room_type for r in spatial.rooms}
    assert RoomType.DOUBLE_HEIGHT_LOBBY in types
    assert RoomType.BASEMENT in types
    assert RoomType.TERRACE in types
