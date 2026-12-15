"""Simulates what an agent does with the tools, without any LLM.

Run from the repo root:  python -m examples.demo_agent_calls

In a real agent loop you pass ``tool_definitions()`` to the model as its tool
list, and for each tool call the model makes you run
``call_tool(name, arguments)`` and send the result back.
"""

import json

from sherlock_tools import call_tool, tool_definitions


def main() -> None:
    print("Tools the agent sees:", [t["name"] for t in tool_definitions()])

    # 1. The agent has run fraud rules and risk scoring (teammates' tools) and proposes a case.
    proposal = call_tool(
        "propose_case_action",
        {
            "subject_type": "provider",
            "subject_id": "PRV-1042",
            "action_type": "review_queue",
            "summary": "PRV-1042 billed the same service twice for three members in October.",
            "rationale": "run_fraud_rules flagged 3 duplicate pairs; get_risk_summary scores them 82-91 (high).",
            "evidence": [
                {"claim_id": "CLM-1", "provider_id": "PRV-1042", "payer": "Acme Health", "service_date": "2026-10-03",
                 "billed_amount": 840.0, "risk_score": 91, "risk_level": "high", "rules_triggered": ["duplicate"]},
                {"claim_id": "CLM-2", "provider_id": "PRV-1042", "payer": "Acme Health", "service_date": "2026-10-03",
                 "billed_amount": 840.0, "risk_score": 82, "risk_level": "high", "rules_triggered": ["duplicate"]},
            ],
        },
    )
    print(json.dumps({k: proposal[k] for k in ("case_id", "status", "message")}, indent=2))

    # 2. At the end of the case the agent writes the report.
    report = call_tool("generate_report", {"format": "excel", "case_ids": [proposal["case_id"]]})
    print(report["message"])

    print(
        "\nThe analyst approves outside the agent:\n"
        f"  python -m sherlock_tools.analyst_cli approve {proposal['case_id']} --analyst <your-id>"
    )


if __name__ == "__main__":
    main()
