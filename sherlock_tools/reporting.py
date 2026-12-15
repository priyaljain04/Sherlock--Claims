"""generate_report: write an Excel or PDF report, marked as draft risk indicators.

The report combines case packages created by ``propose_case_action`` (by
``case_id``) with any extra claim findings the agent passes in. Every page or
sheet carries the draft risk-indicator banner.
"""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .schemas import (
    DRAFT_DISCLAIMER,
    CasePackage,
    ClaimEvidence,
    GenerateReportInput,
    GenerateReportOutput,
)
from .store import CaseStore, JsonFileStore

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_RISK_ORDER = ["critical", "high", "medium", "low", "unscored"]

CASE_COLUMNS = ["Case ID", "Status", "Subject", "Action", "Priority", "Claims", "Total billed", "Max risk", "Summary"]
CLAIM_COLUMNS = ["Claim ID", "Case ID", "Provider", "Payer", "Service date", "Billed", "Risk score", "Risk level", "Rules triggered"]


def default_report_dir() -> Path:
    return Path(os.environ.get("SHERLOCK_REPORT_DIR", "output")).resolve()


@dataclass
class ReportData:
    title: str
    generated_at: datetime
    cases: list[CasePackage]
    claims: list[tuple[ClaimEvidence, str]]  # (claim, case_id or "")
    risk_level_counts: dict[str, int] = field(default_factory=dict)
    rule_counts: dict[str, int] = field(default_factory=dict)

    @property
    def total_billed(self) -> float:
        return round(sum(c.billed_amount or 0.0 for c, _ in self.claims), 2)

    def summary_rows(self) -> list[tuple[str, str]]:
        return [
            ("Generated (UTC)", self.generated_at.strftime("%Y-%m-%d %H:%M")),
            ("Cases", str(len(self.cases))),
            ("Cases pending approval", str(sum(c.status == "pending_approval" for c in self.cases))),
            ("Cases approved", str(sum(c.status == "approved" for c in self.cases))),
            ("Cases rejected", str(sum(c.status == "rejected" for c in self.cases))),
            ("Claims", str(len(self.claims))),
            ("Total billed", f"{self.total_billed:,.2f}"),
        ]

    def case_rows(self) -> list[list]:
        return [
            [
                c.case_id,
                c.status.replace("_", " "),
                f"{c.subject_type}: {c.subject_id}",
                c.action_type.replace("_", " "),
                c.priority,
                c.claim_count,
                c.total_billed,
                c.max_risk_score if c.max_risk_score is not None else "",
                c.summary,
            ]
            for c in self.cases
        ]

    def claim_rows(self) -> list[list]:
        return [
            [
                e.claim_id,
                case_id,
                e.provider_id or "",
                e.payer or "",
                e.service_date.isoformat() if e.service_date else "",
                e.billed_amount if e.billed_amount is not None else "",
                e.risk_score if e.risk_score is not None else "",
                e.risk_level or "unscored",
                ", ".join(e.rules_triggered),
            ]
            for e, case_id in self.claims
        ]


def collect_report_data(params: GenerateReportInput, store: Optional[CaseStore] = None) -> ReportData:
    """Gather cases and findings into one de-duplicated data set (no file output)."""
    store = store or JsonFileStore()
    cases = [store.get_package(cid) for cid in dict.fromkeys(params.case_ids)]

    claims: list[tuple[ClaimEvidence, str]] = []
    seen: set[str] = set()
    for case in cases:
        for e in case.evidence:
            if e.claim_id not in seen:
                seen.add(e.claim_id)
                claims.append((e, case.case_id))
    for e in params.findings:
        if e.claim_id not in seen:
            seen.add(e.claim_id)
            claims.append((e, ""))

    claims.sort(key=lambda ce: (-(ce[0].risk_score or -1), ce[0].claim_id))
    level_counts = Counter(e.risk_level or "unscored" for e, _ in claims)
    return ReportData(
        title=params.title,
        generated_at=datetime.now(timezone.utc),
        cases=cases,
        claims=claims,
        risk_level_counts={lvl: level_counts[lvl] for lvl in _RISK_ORDER if level_counts[lvl]},
        rule_counts=dict(Counter(r for e, _ in claims for r in e.rules_triggered).most_common()),
    )


def _safe_filename(name: Optional[str], generated_at: datetime) -> str:
    base = _SAFE_NAME_RE.sub("_", Path(name).stem if name else "").strip("._")
    return base or f"sherlock_report_{generated_at.strftime('%Y%m%d_%H%M%S')}"


# --------------------------------------------------------------------------- #
# Writers
# --------------------------------------------------------------------------- #


def write_excel(data: ReportData, path: Path) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    banner_fill = PatternFill("solid", fgColor="FDE9D9")
    header_fill = PatternFill("solid", fgColor="DDE3EA")
    bold = Font(bold=True)

    def start_sheet(ws, heading: str) -> int:
        ws["A1"] = data.title
        ws["A1"].font = Font(bold=True, size=14)
        ws["A2"] = DRAFT_DISCLAIMER
        ws["A2"].font = Font(bold=True, color="9C0006")
        ws["A2"].fill = banner_fill
        ws["A3"] = heading
        ws["A3"].font = bold
        return 5

    def table(ws, row: int, columns: list[str], rows: list[list]) -> None:
        for col, name in enumerate(columns, start=1):
            cell = ws.cell(row=row, column=col, value=name)
            cell.font = bold
            cell.fill = header_fill
        for r, values in enumerate(rows, start=row + 1):
            for col, value in enumerate(values, start=1):
                ws.cell(row=r, column=col, value=value).alignment = Alignment(vertical="top", wrap_text=True)
        for col, name in enumerate(columns, start=1):
            width = max([len(str(name))] + [len(str(v[col - 1])) for v in rows]) + 2
            ws.column_dimensions[get_column_letter(col)].width = min(width, 60)
        ws.freeze_panes = ws.cell(row=row + 1, column=1)

    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    row = start_sheet(ws, "Summary")
    table(ws, row, ["Metric", "Value"], [list(r) for r in data.summary_rows()])
    row += len(data.summary_rows()) + 2
    ws.cell(row=row, column=1, value="Risk level distribution").font = bold
    table(ws, row + 1, ["Risk level", "Claims"], [[k, v] for k, v in data.risk_level_counts.items()])
    ws.freeze_panes = None

    ws = wb.create_sheet("Cases")
    table(ws, start_sheet(ws, "Case packages"), CASE_COLUMNS, data.case_rows())

    ws = wb.create_sheet("Claims")
    table(ws, start_sheet(ws, "Claims"), CLAIM_COLUMNS, data.claim_rows())

    ws = wb.create_sheet("Rules")
    table(ws, start_sheet(ws, "Rules triggered"), ["Rule", "Claims"], [[k, v] for k, v in data.rule_counts.items()])

    wb.save(path)


def write_pdf(data: ReportData, path: Path) -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()
    cell = styles["BodyText"].clone("cell", fontSize=7.5, leading=9)
    banner = styles["BodyText"].clone("banner", textColor=colors.HexColor("#9C0006"), fontName="Helvetica-Bold")

    def draft_marks(canvas, doc) -> None:
        canvas.saveState()
        width, height = doc.pagesize
        canvas.setFont("Helvetica-Bold", 90)
        canvas.setFillColor(colors.Color(0.85, 0.2, 0.2, alpha=0.08))
        canvas.translate(width / 2, height / 2)
        canvas.rotate(30)
        canvas.drawCentredString(0, 0, "DRAFT")
        canvas.restoreState()
        canvas.setFont("Helvetica", 7)
        canvas.drawString(12 * mm, 8 * mm, "Draft risk indicators. Not a determination of fraud.")
        canvas.drawRightString(width - 12 * mm, 8 * mm, f"Page {doc.page}")

    def make_table(columns: list[str], rows: list[list], widths: Optional[list[float]] = None) -> Table:
        body = [[Paragraph(f"<b>{c}</b>", cell) for c in columns]]
        body += [[Paragraph(_escape(v), cell) for v in r] for r in rows] or [[Paragraph("None", cell)] + [""] * (len(columns) - 1)]
        t = Table(body, colWidths=widths, repeatRows=1)
        t.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DDE3EA")),
                    ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        return t

    page = landscape(A4)
    usable = page[0] - 24 * mm
    doc = SimpleDocTemplate(
        str(path), pagesize=page, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=14 * mm,
        title=data.title,
    )
    story = [
        Paragraph(_escape(data.title), styles["Title"]),
        Paragraph(DRAFT_DISCLAIMER, banner),
        Spacer(1, 6),
        Paragraph("Summary", styles["Heading2"]),
        make_table(["Metric", "Value"], [list(r) for r in data.summary_rows()], [60 * mm, 60 * mm]),
        Paragraph("Risk level distribution", styles["Heading2"]),
        make_table(["Risk level", "Claims"], [[k, v] for k, v in data.risk_level_counts.items()], [60 * mm, 60 * mm]),
        Paragraph("Case packages", styles["Heading2"]),
        make_table(CASE_COLUMNS, data.case_rows(), [f * usable for f in (.13, .08, .12, .08, .06, .05, .08, .06, .34)]),
    ]
    for case in data.cases:
        story += [
            Paragraph(f"{case.case_id}: rationale", styles["Heading3"]),
            Paragraph(_escape(case.rationale), styles["BodyText"]),
        ]
        for edit in case.edit_history:
            story.append(
                Paragraph(_escape(f"Edited by {edit['edited_by']}: {', '.join(edit['changes'])}"), cell)
            )
        if case.decided_by:
            story.append(
                Paragraph(
                    _escape(f"Decision: {case.status} by {case.decided_by}"
                            + (f". Comment: {case.decision_comment}" if case.decision_comment else "")),
                    cell,
                )
            )
    story += [
        Paragraph("Claims", styles["Heading2"]),
        make_table(CLAIM_COLUMNS, data.claim_rows(), [f * usable for f in (.1, .13, .1, .1, .08, .08, .07, .07, .27)]),
        Paragraph("Rules triggered", styles["Heading2"]),
        make_table(["Rule", "Claims"], [[k, v] for k, v in data.rule_counts.items()], [80 * mm, 30 * mm]),
    ]
    doc.build(story, onFirstPage=draft_marks, onLaterPages=draft_marks)


def _escape(value) -> str:
    if isinstance(value, float):
        value = f"{value:,.2f}"
    return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# --------------------------------------------------------------------------- #
# Tool
# --------------------------------------------------------------------------- #


def generate_report(
    params: GenerateReportInput,
    store: Optional[CaseStore] = None,
    output_dir: Optional[str | Path] = None,
) -> GenerateReportOutput:
    """Generate an Excel or PDF report at the end of a case, marked as draft risk indicators.

    Include case packages by ``case_id`` (from propose_case_action) and/or
    extra claim findings. The report has a summary, risk-level distribution,
    case packages, claim details and rule counts. The file goes to ``output/``
    (configurable with ``SHERLOCK_REPORT_DIR``, not by the agent), and each
    report is logged in ``output/report_history.jsonl``.
    """
    data = collect_report_data(params, store)
    out_dir = Path(output_dir).resolve() if output_dir else default_report_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    ext = "xlsx" if params.format == "excel" else "pdf"
    path = out_dir / f"{_safe_filename(params.filename, data.generated_at)}.{ext}"

    (write_excel if params.format == "excel" else write_pdf)(data, path)

    output = GenerateReportOutput(
        file_path=str(path),
        format=params.format,
        generated_at=data.generated_at,
        case_count=len(data.cases),
        claim_count=len(data.claims),
        total_billed=data.total_billed,
        draft=True,
        message=f"Draft {params.format.upper()} report written to {path} "
        f"({len(data.cases)} case(s), {len(data.claims)} claim(s)).",
    )
    _append_history(out_dir, output, params)
    return output


def _append_history(out_dir: Path, output: GenerateReportOutput, params: GenerateReportInput) -> None:
    """Append one line per report to ``<output dir>/report_history.jsonl``."""
    entry = output.model_dump(mode="json", exclude={"message"}) | {"title": params.title, "case_ids": params.case_ids}
    with (out_dir / "report_history.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")
