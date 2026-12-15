import json

import pytest
from openpyxl import load_workbook
from pydantic import ValidationError

from sherlock_tools import (
    DRAFT_DISCLAIMER,
    ApprovalError,
    GenerateReportInput,
    JsonFileStore,
    ProposeCaseActionInput,
    call_tool,
    generate_report,
    propose_case_action,
    record_analyst_decision,
    tool_definitions,
)

EVIDENCE = [
    {"claim_id": "C1", "provider_id": "P9", "payer": "Acme", "service_date": "2026-10-01",
     "billed_amount": 1200.0, "risk_score": 88, "risk_level": "high", "rules_triggered": ["duplicate", "upcoding"]},
    {"claim_id": "C2", "provider_id": "P9", "billed_amount": 300.5, "risk_score": 95, "risk_level": "critical",
     "rules_triggered": ["duplicate"]},
    {"claim_id": "C1", "provider_id": "P9", "billed_amount": 1200.0},  # duplicate, dropped
]


def proposal(**overrides):
    args = {
        "subject_type": "provider", "subject_id": "P9", "action_type": "review_queue",
        "summary": "Provider P9 shows duplicate billing.", "rationale": "Two claims triggered duplicate rules.",
        "evidence": EVIDENCE,
    }
    args.update(overrides)
    return ProposeCaseActionInput.model_validate(args)


@pytest.fixture
def store(tmp_path):
    return JsonFileStore(tmp_path / "data")


def test_propose_builds_package_and_saves_nothing(store):
    out = propose_case_action(proposal(), store=store)
    pkg = out.package
    assert out.status == "pending_approval" and out.approval_required
    assert pkg.claim_count == 2 and pkg.total_billed == 1500.5
    assert pkg.priority == "urgent"  # derived from the critical claim
    assert pkg.rule_counts == {"duplicate": 2, "upcoding": 1}
    assert store.get_package(out.case_id).status == "pending_approval"
    assert store.read_records("review_queue") == [] and store.read_records("case_note") == []


def test_explicit_priority_wins(store):
    assert propose_case_action(proposal(priority="low"), store=store).package.priority == "low"


def test_approve_saves_record_once(store):
    case_id = propose_case_action(proposal(), store=store).case_id
    pkg = record_analyst_decision(case_id, True, "analyst1", "ok", store=store)
    assert pkg.status == "approved" and pkg.saved_record_id.startswith("RQ-")
    [rec] = store.read_records("review_queue")
    assert rec["case_id"] == case_id and rec["approved_by"] == "analyst1" and rec["claim_ids"] == ["C1", "C2"]
    with pytest.raises(ApprovalError):
        record_analyst_decision(case_id, True, "analyst1", store=store)


def test_reject_saves_nothing(store):
    case_id = propose_case_action(proposal(action_type="case_note"), store=store).case_id
    assert record_analyst_decision(case_id, False, "analyst1", store=store).status == "rejected"
    assert store.read_records("case_note") == []


def test_approve_case_note(store):
    case_id = propose_case_action(proposal(action_type="case_note"), store=store).case_id
    record_analyst_decision(case_id, True, "a1", store=store)
    assert store.read_records("case_note")[0]["record_id"].startswith("NOTE-")


def test_input_validation():
    with pytest.raises(ValidationError):
        proposal(evidence=[])
    with pytest.raises(ValidationError):
        proposal(unexpected="x")
    with pytest.raises(ValidationError):
        GenerateReportInput(format="excel")


def test_excel_report(store, tmp_path):
    case_id = propose_case_action(proposal(), store=store).case_id
    params = GenerateReportInput(format="excel", case_ids=[case_id], findings=[{"claim_id": "C3", "billed_amount": 10}],
                                 filename="../../evil name")
    out = generate_report(params, store=store, output_dir=tmp_path / "reports")
    assert out.file_path == str((tmp_path / "reports" / "evil_name.xlsx").resolve())
    assert (out.case_count, out.claim_count, out.total_billed, out.draft) == (1, 3, 1510.5, True)
    wb = load_workbook(out.file_path)
    assert wb.sheetnames == ["Summary", "Cases", "Claims", "Rules"]
    for ws in wb:
        assert ws["A2"].value == DRAFT_DISCLAIMER
    claim_ids = [ws_row[0] for ws_row in wb["Claims"].iter_rows(min_row=6, values_only=True)]
    assert claim_ids == ["C2", "C1", "C3"]  # sorted by risk score


def test_pdf_report(store, tmp_path):
    case_id = propose_case_action(proposal(summary="Tags <b> & stuff here"), store=store).case_id
    record_analyst_decision(case_id, True, "a1", "fine", store=store)
    out = generate_report(GenerateReportInput(format="pdf", case_ids=[case_id]), store=store, output_dir=tmp_path)
    data = open(out.file_path, "rb").read()
    assert data.startswith(b"%PDF") and out.file_path.endswith(".pdf")


def test_registry_definitions_are_json_schema():
    defs = {d["name"]: d for d in tool_definitions()}
    assert set(defs) == {"propose_case_action", "generate_report"}
    for d in defs.values():
        assert d["description"] and d["input_schema"]["type"] == "object"
        json.dumps(d)
    assert "evidence" in defs["propose_case_action"]["input_schema"]["required"]


def test_call_tool_roundtrip_and_errors(store, tmp_path, monkeypatch):
    monkeypatch.setenv("SHERLOCK_REPORT_DIR", str(tmp_path / "r"))
    args = proposal().model_dump(mode="json", exclude_none=True)
    out = call_tool("propose_case_action", args, store=store)
    assert out["status"] == "pending_approval"
    rep = call_tool("generate_report", {"format": "excel", "case_ids": [out["case_id"]]}, store=store)
    assert rep["claim_count"] == 2
    assert "error" in call_tool("record_analyst_decision", {}, store=store)
    assert call_tool("propose_case_action", {"subject_type": "x"}, store=store)["error"] == "Invalid arguments."
    assert "not found" in call_tool("generate_report", {"format": "pdf", "case_ids": ["CASE-000000000000"]}, store=store)["error"]
    assert "not found" in call_tool("generate_report", {"format": "pdf", "case_ids": ["../etc"]}, store=store)["error"]


def test_analyst_edit_then_approve(store):
    from sherlock_tools import AnalystEdits, edit_case_package

    case_id = propose_case_action(proposal(), store=store).case_id
    pkg = edit_case_package(case_id, "a1", AnalystEdits(action_type="case_note", priority="medium"), store=store)
    assert pkg.status == "pending_approval" and pkg.priority == "medium"
    assert set(pkg.edit_history[0]["changes"]) == {"action_type", "priority"}
    record_analyst_decision(case_id, True, "a1", store=store)
    assert len(store.read_records("case_note")) == 1 and store.read_records("review_queue") == []
    with pytest.raises(ApprovalError):
        edit_case_package(case_id, "a1", AnalystEdits(priority="low"), store=store)


def test_report_history(store, tmp_path):
    case_id = propose_case_action(proposal(), store=store).case_id
    for fmt in ("excel", "pdf"):
        generate_report(GenerateReportInput(format=fmt, case_ids=[case_id]), store=store, output_dir=tmp_path)
    lines = (tmp_path / "report_history.jsonl").read_text().splitlines()
    assert [json.loads(line)["format"] for line in lines] == ["excel", "pdf"]
