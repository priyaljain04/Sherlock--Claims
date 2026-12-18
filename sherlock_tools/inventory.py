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
