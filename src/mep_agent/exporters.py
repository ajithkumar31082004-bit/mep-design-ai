"""CSV, JSON, and Markdown exporters for MEP equipment schedules and QA/QC validation logs."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from mep_agent.models import Discipline, MEPDesignOutput, ValidationReport


def export_equipment_csv(design: MEPDesignOutput, output_path: str | Path) -> Path:
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "tag",
        "discipline",
        "category",
        "description",
        "room_id",
        "room_name",
        "quantity",
        "position_x_m",
        "position_y_m",
        "capacity",
        "electrical_load_kw",
        "dimensions_mm",
        "code_reference",
        "notes",
    ]
    with out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for item in design.equipment_schedule:
            row = item.model_dump()
            row["discipline"] = item.discipline.value
            writer.writerow(row)
    return out


def export_equipment_json(design: MEPDesignOutput, output_path: str | Path) -> Path:
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "source_file": design.spatial_model.source_file,
        "floor_name": design.spatial_model.floor_name,
        "routing": design.routing.model_dump(mode="json"),
        "metrics_by_discipline": {
            disc.value: res.metrics for disc, res in design.results.items()
        },
        "equipment_schedule": [item.model_dump(mode="json") for item in design.equipment_schedule],
        "electrical_panel_schedule": [
            c.model_dump(mode="json")
            for c in (design.results[Discipline.ELECTRICAL].circuits if Discipline.ELECTRICAL in design.results else [])
        ],
    }
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return out


def export_validation_json(report: ValidationReport, output_path: str | Path) -> Path:
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report.model_dump(mode="json"), indent=2), encoding="utf-8")
    return out


def export_validation_markdown(report: ValidationReport, output_path: str | Path) -> Path:
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    status = "PASS" if report.passed else "FAIL"
    lines = [
        f"# MEP QA/QC Validation Report ({status})",
        "",
        f"- **Source Drawing**: `{report.source_file}`",
        f"- **Total Checks Run**: {report.total_checks_run}",
        f"- **Errors**: {report.error_count}",
        f"- **Warnings**: {report.warning_count}",
        f"- **Info**: {report.info_count}",
        "",
    ]
    if not report.issues:
        lines.append("All deterministic engineering checks passed with zero clashes or code violations.")
    else:
        lines.extend([
            "## Findings",
            "",
            "| ID | Severity | Discipline | Rule | Element | Measured | Limit | Message |",
            "|---|---|---|---|---|---|---|---|",
        ])
        for iss in report.issues:
            lines.append(
                f"| {iss.check_id} | {iss.severity.value} | {iss.discipline.value} | {iss.rule_code} "
                f"| {iss.element_id or '-'} | {iss.measured_value if iss.measured_value is not None else '-'} "
                f"| {iss.limit_value if iss.limit_value is not None else '-'} | {iss.message} |"
            )
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out
