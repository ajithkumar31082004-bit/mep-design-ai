"""Optional MATLAB (.m) layout script exporter matching Section 4 CAD drafting requirements."""

from __future__ import annotations

from pathlib import Path
from mep_agent.models import Discipline, MEPDesignOutput


_COLOR_MAP = {
    Discipline.HVAC: "[0, 0.7, 0.9]",
    Discipline.FIRE: "[0.9, 0.1, 0.1]",
    Discipline.ELECTRICAL: "[0.9, 0.65, 0.0]",
    Discipline.PLUMBING: "[0.1, 0.4, 0.9]",
}


def write_matlab_script(design: MEPDesignOutput, output_path: str | Path) -> Path:
    """Export a standalone MATLAB script plotting rooms, columns, ducts, and MEP devices."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    spatial = design.spatial_model

    lines: list[str] = [
        "% Auto-generated MEP Design AI Layout Plot Script",
        f"% Source: {spatial.source_file}",
        f"% Floor: {spatial.floor_name}",
        "figure('Name', 'MEP Design AI Layout', 'Color', 'w');",
        "hold on; axis equal; grid on;",
        "xlabel('X (m)'); ylabel('Y (m)');",
        f"title('MEP Coordinated Layout - {spatial.floor_name}');",
        "",
    ]

    if spatial.floor_plate:
        xs = [p[0] for p in spatial.floor_plate] + [spatial.floor_plate[0][0]]
        ys = [p[1] for p in spatial.floor_plate] + [spatial.floor_plate[0][1]]
        lines.append(f"plot({xs}, {ys}, 'k-', 'LineWidth', 2.0);")

    for room in spatial.rooms:
        xs = [p[0] for p in room.polygon] + [room.polygon[0][0]]
        ys = [p[1] for p in room.polygon] + [room.polygon[0][1]]
        safe_name = room.name.replace("'", "")
        lines.append(f"plot({xs}, {ys}, 'Color', [0.5 0.5 0.5], 'LineWidth', 1.0);")
        lines.append(f"text({room.centroid.x}, {room.centroid.y}, '{safe_name}', 'HorizontalAlignment', 'center', 'FontSize', 7);")

    for col in spatial.columns:
        pts = col.polygon_coords
        xs = [p[0] for p in pts] + [pts[0][0]]
        ys = [p[1] for p in pts] + [pts[0][1]]
        lines.append(f"fill({xs}, {ys}, [0.3 0.3 0.3]);")

    for disc, res in design.results.items():
        c = _COLOR_MAP.get(disc, "[0 0 0]")
        for duct in res.ducts:
            safe_tag = duct.tag.replace("'", "")
            lines.append(
                f"plot([{duct.start.x}, {duct.end.x}], [{duct.start.y}, {duct.end.y}], 'Color', {c}, 'LineWidth', 2.0);"
            )
            mx = (duct.start.x + duct.end.x) / 2.0
            my = (duct.start.y + duct.end.y) / 2.0
            lines.append(f"text({mx:.3f}, {my:.3f}, '{safe_tag}', 'Color', {c}, 'FontSize', 6);")
        for blk in res.blocks:
            lines.append(
                f"plot({blk.position.x}, {blk.position.y}, 'o', 'MarkerSize', 5, 'Color', {c}, 'MarkerFaceColor', {c});"
            )

    lines.append("hold off;")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out
