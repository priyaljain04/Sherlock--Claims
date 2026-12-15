"""Typed input and output schemas shared by the Sherlock agent tools.

Every tool takes one pydantic input model and returns one pydantic output
model. The JSON schema an LLM agent sees is generated from these models
(see ``sherlock_tools.registry``), so field descriptions here double as the
agent-facing documentation.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

RiskLevel = Literal["low", "medium", "high", "critical"]
Priority = Literal["low", "medium", "high", "urgent"]
ActionType = Literal["case_note", "review_queue"]
SubjectType = Literal["claim", "provider"]
CaseStatus = Literal["pending_approval", "approved", "rejected"]
ReportFormat = Literal["excel", "pdf"]

DRAFT_DISCLAIMER = (
    "DRAFT RISK INDICATORS. These findings are rule-based risk signals for "
    "analyst review. They are not determinations of fraud, waste or abuse."
)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ClaimEvidence(_Strict):
    """One claim and the risk signals found on it."""

    claim_id: str = Field(..., min_length=1, description="Claim identifier.")
    provider_id: Optional[str] = Field(None, description="Billing provider identifier.")
    payer: Optional[str] = Field(None, description="Payer name or identifier.")
    service_date: Optional[date] = Field(None, description="Date of service (YYYY-MM-DD).")
    billed_amount: Optional[float] = Field(None, ge=0, description="Billed amount in currency units.")
    risk_score: Optional[float] = Field(
        None, ge=0, le=100, description="Rule-based risk score, 0 to 100 (from get_risk_summary)."
    )
    risk_level: Optional[RiskLevel] = Field(None, description="Risk level (from get_risk_summary).")
    rules_triggered: list[str] = Field(
        default_factory=list,
        description="Names of fraud rules this claim triggered (from run_fraud_rules), e.g. 'duplicate', 'upcoding'.",
    )
    notes: Optional[str] = Field(None, description="Short free-text note about this claim.")


# --------------------------------------------------------------------------- #
# propose_case_action
# --------------------------------------------------------------------------- #


class ProposeCaseActionInput(_Strict):
    """Input for ``propose_case_action``."""

    subject_type: SubjectType = Field(..., description="Whether the case is about a single claim or a provider.")
    subject_id: str = Field(..., min_length=1, description="The claim_id or provider_id the case is about.")
    action_type: ActionType = Field(
        ...,
        description=(
            "What to save once the analyst approves: 'case_note' records the finding on the subject; "
            "'review_queue' adds the subject to the manual review queue."
        ),
    )
    summary: str = Field(..., min_length=10, max_length=500, description="One or two sentence summary of the concern.")
    rationale: str = Field(
        ..., min_length=10, max_length=4000, description="Why this action is proposed, citing the evidence."
    )
    evidence: list[ClaimEvidence] = Field(
        ..., min_length=1, description="Claims supporting the case. At least one is required."
    )
    priority: Optional[Priority] = Field(
        None, description="Priority. If omitted it is derived from the highest risk level in the evidence."
    )


class CasePackage(_Strict):
    """The full case package, as stored and as shown to the analyst."""

    case_id: str
    status: CaseStatus
    created_at: datetime
    subject_type: SubjectType
    subject_id: str
    action_type: ActionType
    priority: Priority
    summary: str
    rationale: str
    evidence: list[ClaimEvidence]
    claim_count: int
    total_billed: float
    max_risk_score: Optional[float]
    risk_level_counts: dict[str, int]
    rule_counts: dict[str, int]
    disclaimer: str = DRAFT_DISCLAIMER
    decided_by: Optional[str] = None
    decided_at: Optional[datetime] = None
    decision_comment: Optional[str] = None
    saved_record_id: Optional[str] = None
    edit_history: list[dict] = Field(
        default_factory=list, description="Analyst edits made before the decision: who, when, and old/new values."
    )


class AnalystEdits(_Strict):
    """Fields an analyst may change on a pending case package before deciding."""

    action_type: Optional[ActionType] = None
    priority: Optional[Priority] = None
    summary: Optional[str] = Field(None, min_length=10, max_length=500)
    rationale: Optional[str] = Field(None, min_length=10, max_length=4000)


class ProposeCaseActionOutput(_Strict):
    """Output of ``propose_case_action``."""

    case_id: str = Field(..., description="Identifier of the proposed case package.")
    status: CaseStatus = Field(..., description="Always 'pending_approval' when first proposed.")
    approval_required: bool = Field(True, description="True: nothing is saved until an analyst approves.")
    message: str = Field(..., description="What happened and what the analyst must do next.")
    package: CasePackage


# --------------------------------------------------------------------------- #
# generate_report
# --------------------------------------------------------------------------- #


class GenerateReportInput(_Strict):
    """Input for ``generate_report``."""

    format: ReportFormat = Field(..., description="Report file format: 'excel' (.xlsx) or 'pdf'.")
    title: str = Field(
        "Sherlock Claims Risk Report", min_length=1, max_length=120, description="Title printed on the report."
    )
    case_ids: list[str] = Field(
        default_factory=list, description="Case packages (from propose_case_action) to include, by case_id."
    )
    findings: list[ClaimEvidence] = Field(
        default_factory=list, description="Additional claim findings to include that are not part of a case."
    )
    filename: Optional[str] = Field(
        None,
        max_length=80,
        description="Optional base file name without extension. Defaults to a timestamped name.",
    )

    @model_validator(mode="after")
    def _needs_content(self) -> "GenerateReportInput":
        if not self.case_ids and not self.findings:
            raise ValueError("Provide at least one case_id or one finding.")
        return self


class GenerateReportOutput(_Strict):
    """Output of ``generate_report``."""

    file_path: str = Field(..., description="Absolute path of the generated report file.")
    format: ReportFormat
    generated_at: datetime
    case_count: int
    claim_count: int
    total_billed: float
    draft: bool = Field(True, description="Reports are always marked as draft risk indicators.")
    message: str
