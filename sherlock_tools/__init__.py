"""Sherlock-Claims agent tools: propose_case_action and generate_report."""

from .cases import (
    ApprovalError,
    build_case_package,
    edit_case_package,
    propose_case_action,
    record_analyst_decision,
)
from .registry import TOOLS, call_tool, tool_definitions
from .reporting import generate_report
from .schemas import (
    DRAFT_DISCLAIMER,
    AnalystEdits,
    CasePackage,
    ClaimEvidence,
    GenerateReportInput,
    GenerateReportOutput,
    ProposeCaseActionInput,
    ProposeCaseActionOutput,
)
from .store import CaseNotFoundError, CaseStore, JsonFileStore

__all__ = [
    "AnalystEdits",
    "edit_case_package",
    "ApprovalError",
    "CaseNotFoundError",
    "CasePackage",
    "CaseStore",
    "ClaimEvidence",
    "DRAFT_DISCLAIMER",
    "GenerateReportInput",
    "GenerateReportOutput",
    "JsonFileStore",
    "ProposeCaseActionInput",
    "ProposeCaseActionOutput",
    "TOOLS",
    "build_case_package",
    "call_tool",
    "generate_report",
    "propose_case_action",
    "record_analyst_decision",
    "tool_definitions",
]
