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


def test_custom_layer_map_units_and_open_line_polygonize(tmp_path: Path):
    import json
    import ezdxf
    from mep_agent.ingestion import inspect_dxf

    dxf_path = tmp_path / "sanction_like.dxf"
    doc = ezdxf.new(dxfversion="R2018")
    doc.header["$INSUNITS"] = 0  # unset header
    for layer in ("PTZ_WALLS", "PTZ_COL_RCC", "PTZ_TXT", "DIM_IGNORE"):
        doc.layers.add(layer)
    msp = doc.modelspace()

    # Two adjacent rooms drawn purely with open LINE segments in MILLIMETERS (10m x 8m + 8m x 8m)
    lines_mm = [
        ((0, 0), (10000, 0)),
        ((10000, 0), (18000, 0)),
        ((18000, 0), (18000, 8000)),
        ((18000, 8000), (10000, 8000)),
        ((10000, 8000), (0, 8000)),
        ((0, 8000), (0, 0)),
        ((10000, 0), (10000, 8000)),
    ]
    for a, b in lines_mm:
        msp.add_line(a, b, dxfattribs={"layer": "PTZ_WALLS"})
    msp.add_text("OPEN OFFICE", dxfattribs={"layer": "PTZ_TXT", "insert": (5000, 4000)})
    msp.add_text("STAIRCASE", dxfattribs={"layer": "PTZ_TXT", "insert": (14000, 4000)})
    # Column block
    msp.add_lwpolyline(
        [(4750, 3750), (5250, 3750), (5250, 4250), (4750, 4250)],
        close=True,
        dxfattribs={"layer": "PTZ_COL_RCC"},
    )
    # Ignored dimension entity far away that should NOT skew span
    msp.add_line((0, 0), (90000, 90000), dxfattribs={"layer": "DIM_IGNORE"})
    doc.saveas(str(dxf_path))

    lmap_path = tmp_path / "layer_map.json"
    lmap_path.write_text(json.dumps({
        "wall": ["^PTZ_WALLS$"],
        "column": ["^PTZ_COL_RCC$"],
        "text": ["^PTZ_TXT$"],
        "ignore": ["^DIM_"],
    }), encoding="utf-8")

    # Inspect reports layers and mm heuristic
    audit = inspect_dxf(dxf_path, units_override="mm")
    assert audit["detected_unit"] == "mm"
    assert audit["layer_count"] == 4
    assert "PTZ_WALLS" in audit["layers"]

    # Ingest reconstructs rooms via polygonization & honors ignore/units
    spatial = ingest_drawing(dxf_path, layer_map_path=lmap_path, units_override="mm")
    assert len(spatial.rooms) == 2
    assert len(spatial.columns) == 1
    types = {r.room_type for r in spatial.rooms}
    assert RoomType.OFFICE in types
    assert RoomType.STAIRCASE in types
    assert any("Polygonized" in n for n in spatial.notes)

