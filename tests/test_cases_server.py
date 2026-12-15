import json

import anyio
from mcp.client import Client

from servers.cases_server import server


def _payload(result):
    return result.structured_content or json.loads(result.content[0].text)


def test_cases_server_exposes_only_agent_tools_and_runs_them(tmp_path, monkeypatch):
    monkeypatch.setenv("SHERLOCK_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SHERLOCK_REPORT_DIR", str(tmp_path / "out"))

    async def run():
        async with Client(server) as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}
            assert set(tools) == {"propose_case_action", "generate_report"}
            assert "evidence" in tools["propose_case_action"].input_schema["required"]

            proposed = _payload(await client.call_tool("propose_case_action", {
                "subject_type": "claim", "subject_id": "C1", "action_type": "case_note",
                "summary": "Claim C1 was billed twice.", "rationale": "Duplicate rule hit, score 90.",
                "evidence": [{"claim_id": "C1", "billed_amount": 50, "risk_level": "high"}],
            }))
            assert proposed["status"] == "pending_approval"

            report = _payload(await client.call_tool("generate_report", {"format": "excel", "case_ids": [proposed["case_id"]]}))
            assert report["claim_count"] == 1 and report["file_path"].startswith(str(tmp_path / "out"))

            bad = _payload(await client.call_tool("generate_report", {"format": "pdf"}))
            assert bad["error"] == "Invalid arguments."

    anyio.run(run)
