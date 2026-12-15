"""Analyst command line for the approval gate (human use only, not an agent tool).

    python -m sherlock_tools.analyst_cli show CASE-XXXXXXXXXXXX
    python -m sherlock_tools.analyst_cli edit CASE-XXXXXXXXXXXX --analyst jdoe --priority high --summary "..."
    python -m sherlock_tools.analyst_cli approve CASE-XXXXXXXXXXXX --analyst jdoe --comment "Confirmed"
    python -m sherlock_tools.analyst_cli reject CASE-XXXXXXXXXXXX --analyst jdoe --comment "Expected billing"
"""

from __future__ import annotations

import argparse
import sys

from .cases import ApprovalError, edit_case_package, record_analyst_decision
from .schemas import AnalystEdits
from .store import CaseNotFoundError, JsonFileStore


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sherlock-analyst", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    show = sub.add_parser("show", help="Print a case package.")
    show.add_argument("case_id")
    for name in ("approve", "reject"):
        p = sub.add_parser(name, help=f"{name.capitalize()} a pending case package.")
        p.add_argument("case_id")
        p.add_argument("--analyst", required=True, help="Your analyst id.")
        p.add_argument("--comment", default=None)
    edit = sub.add_parser("edit", help="Edit a pending case package before deciding.")
    edit.add_argument("case_id")
    edit.add_argument("--analyst", required=True, help="Your analyst id.")
    edit.add_argument("--action-type", choices=["case_note", "review_queue"])
    edit.add_argument("--priority", choices=["low", "medium", "high", "urgent"])
    edit.add_argument("--summary")
    edit.add_argument("--rationale")
    args = parser.parse_args(argv)

    store = JsonFileStore()
    try:
        if args.command == "show":
            print(store.get_package(args.case_id).model_dump_json(indent=2))
            return 0
        if args.command == "edit":
            edits = AnalystEdits(
                action_type=args.action_type, priority=args.priority, summary=args.summary, rationale=args.rationale
            )
            package = edit_case_package(args.case_id, args.analyst, edits, store=store)
            print(f"{package.case_id}: still pending approval, {len(package.edit_history)} edit(s) recorded")
            return 0
        package = record_analyst_decision(
            args.case_id, args.command == "approve", args.analyst, args.comment, store=store
        )
    except CaseNotFoundError:
        print(f"Case not found: {args.case_id}", file=sys.stderr)
        return 1
    except (ApprovalError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    saved = f", saved {package.saved_record_id}" if package.saved_record_id else ""
    print(f"{package.case_id}: {package.status}{saved}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
