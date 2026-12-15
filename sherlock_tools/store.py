"""Storage for case packages, case notes and the review queue.

The default ``JsonFileStore`` keeps everything in a local folder so the tools
work without a database. Swap in another implementation of ``CaseStore`` to
point the tools at a real system.
"""

from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path
from typing import Protocol

from .schemas import ActionType, CasePackage

_CASE_ID_RE = re.compile(r"^CASE-[0-9A-F]{12}$")


class CaseNotFoundError(KeyError):
    pass


class CaseStore(Protocol):
    def _records_path(self, kind: ActionType) -> Path:
        return self.base_dir / {"case_note": "case_notes.jsonl", "review_queue": "review_queue.jsonl"}[kind]

    def save_package(self, package: CasePackage) -> None: ...

    def get_package(self, case_id: str) -> CasePackage: ...

    def append_record(self, kind: ActionType, record: dict) -> None: ...

    def read_records(self, kind: ActionType) -> list[dict]: ...


def default_data_dir() -> Path:
    return Path(os.environ.get("SHERLOCK_DATA_DIR", "output")).resolve()


class JsonFileStore:
    """File-backed store.

    Layout::

        <base>/cases/<case_id>.json   one file per case package
        <base>/case_notes.jsonl       saved case notes (approved only)
        <base>/review_queue.jsonl     review-queue entries (approved only)
    """

    def __init__(self, base_dir: str | Path | None = None) -> None:
        self.base_dir = Path(base_dir).resolve() if base_dir else default_data_dir()
        self._lock = threading.Lock()

    def _case_path(self, case_id: str) -> Path:
        if not _CASE_ID_RE.match(case_id):
            raise CaseNotFoundError(case_id)
        return self.base_dir / "cases" / f"{case_id}.json"

    def _records_path(self, kind: ActionType) -> Path:
        return self.base_dir / {"case_note": "case_notes.jsonl", "review_queue": "review_queue.jsonl"}[kind]

    def save_package(self, package: CasePackage) -> None:
        path = self._case_path(package.case_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(package.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(path)

    def get_package(self, case_id: str) -> CasePackage:
        path = self._case_path(case_id)
        if not path.exists():
            raise CaseNotFoundError(case_id)
        return CasePackage.model_validate_json(path.read_text(encoding="utf-8"))

    def append_record(self, kind: ActionType, record: dict) -> None:
        path = self._records_path(kind)
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, default=str) + "\n")

    def read_records(self, kind: ActionType) -> list[dict]:
        path = self._records_path(kind)
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
