"""propose_case_action: build a case package and stop at the analyst approval gate.

The agent-callable tool, :func:`propose_case_action`, only *proposes*. It
builds the case package, stores it with status ``pending_approval`` and
returns it. It never writes a case note or a review-queue entry.

The approval gate is the analyst's approve, edit or reject on the final
package: :func:`edit_case_package` and :func:`record_analyst_decision`. They
are deliberately **not** registered as agent tools: they are meant to be
called by the front door (``app.py`` / ``chat.py``) or the analyst CLI, so an
LLM cannot approve its own proposal. Only an approved decision saves the case
note or review-queue entry.
"""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import datetime, timezone
from typing import Optional

from .schemas import (
    AnalystEdits,
    CasePackage,
    ClaimEvidence,
    Priority,
    ProposeCaseActionInput,
    ProposeCaseActionOutput,
)
from .store import CaseStore, JsonFileStore

_RISK_TO_PRIORITY: dict[str, Priority] = {
    "low": "low",
    "medium": "medium",
    "high": "high",
    "critical": "urgent",
}
_RISK_ORDER = ["low", "medium", "high", "critical"]


class ApprovalError(RuntimeError):
    """Raised when a decision is recorded on a case that is not pending."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _derive_priority(evidence: list[ClaimEvidence]) -> Priority:
    levels = [e.risk_level for e in evidence if e.risk_level]
    if not levels:
        return "medium"
    return _RISK_TO_PRIORITY[max(levels, key=_RISK_ORDER.index)]


def build_case_package(params: ProposeCaseActionInput) -> CasePackage:
    """Pure function: turn the agent's proposal into a case package (no I/O)."""
    # De-duplicate evidence by claim_id, keeping the first occurrence.
    seen: set[str] = set()
    evidence: list[ClaimEvidence] = []
    for item in params.evidence:
        if item.claim_id not in seen:
            seen.add(item.claim_id)
            evidence.append(item)

    scores = [e.risk_score for e in evidence if e.risk_score is not None]
    return CasePackage(
        case_id=f"CASE-{uuid.uuid4().hex[:12].upper()}",
        status="pending_approval",
        created_at=_now(),
        subject_type=params.subject_type,
        subject_id=params.subject_id,
        action_type=params.action_type,
        priority=params.priority or _derive_priority(evidence),
        summary=params.summary.strip(),
        rationale=params.rationale.strip(),
        evidence=evidence,
        claim_count=len(evidence),
        total_billed=round(sum(e.billed_amount or 0.0 for e in evidence), 2),
        max_risk_score=max(scores) if scores else None,
        risk_level_counts=dict(Counter(e.risk_level or "unscored" for e in evidence)),
        rule_counts=dict(Counter(rule for e in evidence for rule in e.rules_triggered)),
    )


def propose_case_action(
    params: ProposeCaseActionInput, store: Optional[CaseStore] = None
) -> ProposeCaseActionOutput:
    """Build the final case package for a claim or provider and pause for analyst approval.

    Use this when the investigation has enough evidence to recommend that a
    case note be recorded or that the subject be added to the review queue.
    The package is stored as ``pending_approval``. Nothing is written to case
    notes or the review queue until a human analyst approves it outside the
    agent. Tell the analyst the returned ``case_id`` so they can review it.
    """
    store = store or JsonFileStore()
    package = build_case_package(params)
    store.save_package(package)
    target = "a case note" if package.action_type == "case_note" else "a review-queue entry"
    return ProposeCaseActionOutput(
        case_id=package.case_id,
        status=package.status,
        approval_required=True,
        message=(
            f"Case {package.case_id} ({package.priority} priority, {package.claim_count} claim(s)) is waiting "
            f"for analyst approval. Nothing has been saved yet; {target} will be saved only if an analyst approves."
        ),
        package=package,
    )


def edit_case_package(
    case_id: str,
    analyst_id: str,
    edits: AnalystEdits,
    store: Optional[CaseStore] = None,
) -> CasePackage:
    """Human step. NOT an agent tool.

    Lets the analyst change the action, priority, summary or rationale of a
    pending package. The package stays ``pending_approval`` and each change is
    kept in ``edit_history``. Approve or reject afterwards with
    :func:`record_analyst_decision`.
    """
    if not analyst_id or not analyst_id.strip():
        raise ValueError("analyst_id is required.")
    store = store or JsonFileStore()
    package = store.get_package(case_id)
    if package.status != "pending_approval":
        raise ApprovalError(f"Case {case_id} was already {package.status}.")
    changes = {
        field: {"old": getattr(package, field), "new": value}
        for field, value in edits.model_dump(exclude_none=True).items()
        if getattr(package, field) != value
    }
    if not changes:
        return package
    for field, change in changes.items():
        setattr(package, field, change["new"].strip() if isinstance(change["new"], str) else change["new"])
    package.edit_history.append({"edited_by": analyst_id.strip(), "edited_at": _now().isoformat(), "changes": changes})
    store.save_package(package)
    return package


def record_analyst_decision(
    case_id: str,
    approved: bool,
    analyst_id: str,
    comment: Optional[str] = None,
    store: Optional[CaseStore] = None,
) -> CasePackage:
    """Human approval gate. NOT an agent tool.

    Approving saves the case note or review-queue entry and marks the package
    ``approved``. Rejecting marks it ``rejected`` and saves nothing. A case can
    be decided only once.
    """
    if not analyst_id or not analyst_id.strip():
        raise ValueError("analyst_id is required.")
    store = store or JsonFileStore()
    package = store.get_package(case_id)
    if package.status != "pending_approval":
        raise ApprovalError(f"Case {case_id} was already {package.status}.")

    package.decided_by = analyst_id.strip()
    package.decided_at = _now()
    package.decision_comment = comment

    if approved:
        record_id = f"{'NOTE' if package.action_type == 'case_note' else 'RQ'}-{uuid.uuid4().hex[:10].upper()}"
        record = {
            "record_id": record_id,
            "case_id": package.case_id,
            "subject_type": package.subject_type,
            "subject_id": package.subject_id,
            "priority": package.priority,
            "summary": package.summary,
            "rationale": package.rationale,
            "claim_ids": [e.claim_id for e in package.evidence],
            "total_billed": package.total_billed,
            "approved_by": package.decided_by,
            "approved_at": package.decided_at.isoformat(),
            "comment": comment,
            "disclaimer": package.disclaimer,
        }
        if package.action_type == "review_queue":
            record["queue_status"] = "open"
        store.append_record(package.action_type, record)
        package.status = "approved"
        package.saved_record_id = record_id
    else:
        package.status = "rejected"

    store.save_package(package)
    return package
