"""Priyal's read-only claims tools, using the repository's original CSV files.

Like the existing cases/reporting tools, each function accepts a Pydantic
input model and returns a Pydantic output model. No new dependencies.
"""
from __future__ import annotations

import csv
import os
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ClaimsDataset = Literal["synthea_claims", "synpuf_inpatient", "synpuf_outpatient"]
Dataset = Literal["synthea_claims", "synpuf_inpatient", "synpuf_outpatient", "synthea_transactions"]
Dimension = Literal["status", "payer", "provider", "period"]
_REQUIRED = {
    "synthea_claims": ("Id", "PROVIDERID", "SERVICEDATE", "STATUS1", "STATUS2", "STATUSP", "PAYER_NAME"),
    "synthea_transactions": ("ID", "CLAIMID", "TYPE", "AMOUNT"),
    "synpuf_inpatient": ("CLM_ID", "PRVDR_NUM", "CLM_FROM_DT", "CLM_PMT_AMT"),
    "synpuf_outpatient": ("CLM_ID", "PRVDR_NUM", "CLM_FROM_DT", "CLM_PMT_AMT"),
}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProfileDatasetInput(_Strict):
    dataset: Dataset = Field("synthea_claims", description="Repository sample dataset to profile.")


class ProfileDatasetOutput(_Strict):
    dataset: Dataset
    row_count: int
    column_count: int
    unique_ids: int
    missing_columns: list[str]
    missing_values: dict[str, int]
    duplicate_id_rows: int
    invalid_rows: int
    malformed_rows: int
    valid: bool
    notes: list[str]


class _Filters(_Strict):
    dataset: ClaimsDataset = Field("synthea_claims", description="Claim-header dataset; transactions supply Synthea charges.")
    payer: str | None = Field(None, description="Exact payer name, case-insensitive.")
    provider: str | None = Field(None, description="Exact provider identifier.")
    start_date: date | None = Field(None, description="Inclusive service date, YYYY-MM-DD.")
    end_date: date | None = Field(None, description="Inclusive service date, YYYY-MM-DD.")

    @model_validator(mode="after")
    def check_dates(self):
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("start_date must not exceed end_date")
        return self


class GetClaimsInventoryInput(_Filters):
    status: str | None = Field(None, description="Claim status, e.g. CLOSED, OPEN, PENDING, UNKNOWN.")
    group_by: list[Dimension] = Field(default_factory=list, description="Group by status, payer, provider or monthly period.")

    @model_validator(mode="after")
    def check_groups(self):
        if len(set(self.group_by)) != len(self.group_by):
            raise ValueError("group_by must not contain duplicate dimensions")
        return self


class GetPendingClaimsInput(_Filters):
    limit: int = Field(100, ge=1, le=1000, description="Maximum returned claims.")
    offset: int = Field(0, ge=0, description="Number of matching claims to skip.")


class InventoryTotals(_Strict):
    claim_count: int
    total_amount: float | None
    amount_known_claim_count: int
    amount_missing_claim_count: int


class InventoryGroup(InventoryTotals):
    dimensions: dict[str, str]


class GetClaimsInventoryOutput(InventoryTotals):
    dataset: ClaimsDataset
    amount_type: Literal["billed_sample_charges", "claim_payment"]
    groups: list[InventoryGroup]
    notes: list[str]


class PendingClaim(_Strict):
    claim_id: str
    provider_id: str
    payer: str | None
    service_date: date
    status: str
    billed_amount: float | None


class GetPendingClaimsOutput(InventoryTotals):
    dataset: ClaimsDataset
    status_available: bool
    unknown_status_claim_count: int
    claims: list[PendingClaim]
    limit: int
    offset: int
    has_more: bool
    notes: list[str]


def _read(dataset):
    # The agent selects an allowlisted dataset, not an arbitrary filesystem path.
    root = Path(os.environ.get("SHERLOCK_CLAIMS_SOURCE_DIR", Path(__file__).resolve().parents[1]))
    with (root / f"{dataset}_sample.csv").open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        columns = reader.fieldnames or []
        if len(columns) != len(set(columns)):
            raise ValueError(f"{dataset}: duplicate column names")
        rows = list(reader)
    malformed = sum(None in row or None in row.values() for row in rows)
    cleaned = [{key: (row.get(key) or "").strip() for key in columns} for row in rows]
    return columns, cleaned, malformed


def _date(value):
    if len(value) == 8 and value.isdigit():
        return date(int(value[:4]), int(value[4:6]), int(value[6:]))
    if len(value) == 10:
        return date.fromisoformat(value)
    return datetime.fromisoformat(value.replace("Z", "+00:00")).date()


def _amount(value):
    amount = Decimal(value)
    if not amount.is_finite() or amount < 0:
        raise ValueError("Invalid nonnegative monetary amount")
    return amount


def _invalid(dataset, row):
    try:
        if dataset == "synthea_transactions":
            if not all(row[key] for key in ("ID", "CLAIMID", "TYPE")):
                return True
            if row["TYPE"].upper() == "CHARGE":
                _amount(row["AMOUNT"])
        elif dataset == "synthea_claims":
            if not all(row[key] for key in ("Id", "PROVIDERID")):
                return True
            _date(row["SERVICEDATE"])
        else:
            if not all(row[key] for key in ("CLM_ID", "PRVDR_NUM")):
                return True
            _date(row["CLM_FROM_DT"])
            _amount(row["CLM_PMT_AMT"])
    except (KeyError, ValueError, InvalidOperation):
        return True
    return False


def _profile(dataset, columns, rows, malformed):
    missing = sorted(set(_REQUIRED[dataset]) - set(columns))
    ids = Counter(row.get(_REQUIRED[dataset][0], "") for row in rows)
    duplicates = sum(count for key, count in ids.items() if key and count > 1)
    invalid = sum(_invalid(dataset, row) for row in rows) if not missing else len(rows)
    return ProfileDatasetOutput(
        dataset=dataset, row_count=len(rows), column_count=len(columns),
        unique_ids=len(ids) - int("" in ids),
        missing_columns=missing,
        missing_values={key: sum(not row[key] for row in rows) for key in columns},
        duplicate_id_rows=duplicates, invalid_rows=invalid, malformed_rows=malformed,
        valid=not (missing or duplicates or invalid or malformed),
        notes=["Optional blanks are reported but do not automatically invalidate a dataset.",
               "Validation checks the identifiers, dates and amounts used by these tools; it does not certify all clinical fields."])


def profile_dataset(params: ProfileDatasetInput) -> ProfileDatasetOutput:
    """Load a source CSV and report row counts, missing values, duplicates and invalid data."""
    return _profile(params.dataset, *_read(params.dataset))


def _validated(dataset):
    columns, rows, malformed = _read(dataset)
    if not _profile(dataset, columns, rows, malformed).valid:
        raise ValueError(f"{dataset} failed validation; run profile_dataset before analysis.")
    return rows


def _status(row):
    statuses = [row[key].upper() for key in ("STATUS1", "STATUS2", "STATUSP") if row[key]]
    # Any explicitly pending/open account makes the claim pending/open.
    if "PENDING" in statuses:
        return "PENDING"
    if "OPEN" in statuses:
        return "OPEN"
    if statuses and all(s == "CLOSED" for s in statuses):
        return "CLOSED"
    return "UNKNOWN"


def _claims(dataset):
    rows = _validated(dataset)
    if dataset == "synthea_claims":
        charges = defaultdict(Decimal)
        for row in _validated("synthea_transactions"):
            if row["TYPE"].upper() == "CHARGE":
                charges[row["CLAIMID"]] += _amount(row["AMOUNT"])
        return [
            dict(claim_id=r["Id"], provider=r["PROVIDERID"], payer=r["PAYER_NAME"] or None,
                 service_date=_date(r["SERVICEDATE"]), status=_status(r), amount=charges.get(r["Id"]))
            for r in rows
        ]
    return [
        dict(claim_id=r["CLM_ID"], provider=r["PRVDR_NUM"], payer=None,
             service_date=_date(r["CLM_FROM_DT"]), status="UNKNOWN", amount=_amount(r["CLM_PMT_AMT"]))
        for r in rows
    ]


def _filtered(params):
    if params.payer is not None and params.dataset != "synthea_claims":
        raise ValueError("Payer filtering is unavailable for the SynPUF sample files.")
    return [r for r in _claims(params.dataset)
            if (params.payer is None or (r["payer"] or "").casefold() == params.payer.casefold())
            and (params.provider is None or r["provider"] == params.provider)
            and (params.start_date is None or r["service_date"] >= params.start_date)
            and (params.end_date is None or r["service_date"] <= params.end_date)]


def _totals(rows):
    known = [r["amount"] for r in rows if r["amount"] is not None]
    return dict(claim_count=len(rows),
                total_amount=float(sum(known, Decimal(0))) if known or not rows else None,
                amount_known_claim_count=len(known), amount_missing_claim_count=len(rows)-len(known))


def _notes(dataset):
    if dataset == "synthea_claims":
        return ["Amounts are sums of CHARGE transactions matched by CLAIMID to claim Id. "
                "Transaction samples may be incomplete; unmatched amounts are unknown, not zero.",
                "Status is derived from STATUS1/STATUS2/STATUSP: PENDING takes precedence over OPEN; "
                "all populated statuses CLOSED means CLOSED; other or missing statuses are UNKNOWN."]
    return ["Amounts are CLM_PMT_AMT (payments), not billed amounts. "
            "These SynPUF files do not provide payer names or adjudication status; both are unknown."]


def get_claims_inventory(params: GetClaimsInventoryInput) -> GetClaimsInventoryOutput:
    """Count claims and sum observed amounts, with grouping and filters for status, payer, provider and service period."""
    rows = _filtered(params)
    if params.status is not None:
        rows = [r for r in rows if r["status"] == params.status.upper()]
    groups = defaultdict(list)
    if params.group_by:
        for row in rows:
            values = {"period": row["service_date"].strftime("%Y-%m"), **row}
            key = tuple(values[k] or "UNKNOWN" for k in params.group_by)
            groups[key].append(row)
    return GetClaimsInventoryOutput(
        dataset=params.dataset,
        amount_type="billed_sample_charges" if params.dataset == "synthea_claims" else "claim_payment",
        **_totals(rows),
        groups=[InventoryGroup(dimensions=dict(zip(params.group_by, key)), **_totals(group))
                for key, group in sorted(groups.items())],
        notes=_notes(params.dataset))


def get_pending_claims(params: GetPendingClaimsInput) -> GetPendingClaimsOutput:
    """Return explicitly OPEN or PENDING claims, filtered by payer, provider and service dates, with pagination."""
    rows = _filtered(params)
    unknown = sum(r["status"] == "UNKNOWN" for r in rows)
    available = params.dataset == "synthea_claims"
    pending = sorted((r for r in rows if r["status"] in {"OPEN", "PENDING"}),
                     key=lambda r: (r["service_date"], r["claim_id"]))
    page = pending[params.offset:params.offset + params.limit]
    totals = _totals(pending)
    if not available:
        totals["total_amount"] = None
    return GetPendingClaimsOutput(
        dataset=params.dataset, status_available=available, unknown_status_claim_count=unknown,
        **totals, claims=[PendingClaim(claim_id=r["claim_id"], provider_id=r["provider"],
                    payer=r["payer"], service_date=r["service_date"], status=r["status"],
                    billed_amount=float(r["amount"]) if r["amount"] is not None else None) for r in page],
        limit=params.limit, offset=params.offset, has_more=params.offset + params.limit < len(pending),
        notes=_notes(params.dataset) + ([] if available else ["Pending inventory cannot be determined from this dataset."]))
