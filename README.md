# Sherlock--Claims
Claim Analysis and Fraud detection

# Project Plan and Timeline
https://claude.ai/artifact/AiTikrQqBe1p2CqmPJtRkb#002767dc-5cb3

# Application Architecture
https://claude.ai/artifact/C4DRwdq3XPGd1tg2eyighC



# Agent tools: `propose_case_action` and `generate_report`

The two tools on the **cases-server** in the architecture, the only server that writes.
The domain logic is plain Python in `sherlock_tools/` (`cases.py`, `reporting.py`), each tool
with a typed pydantic input and output. `servers/cases_server.py` exposes them over MCP (stdio)
to the agent's MCP client. There is no agent loop here.

| Tool | What it does |
|---|---|
| `propose_case_action` | Builds the final case package for a claim or provider (evidence, totals, risk-level and rule counts, priority) and stores it as `pending_approval`. It saves **nothing** to case notes or the review queue. |
| `generate_report` | Writes an Excel (`.xlsx`) or PDF report from case packages and/or extra findings. Every sheet and page is marked as draft risk indicators. |

**Approval gate.** The analyst's approve, edit or reject on the final package is the only path that
saves a case note or review-queue entry. `edit_case_package` and `record_analyst_decision` are called by
the front door (`app.py` / `chat.py`) when the agent loop pauses, or from the terminal with
`python -m sherlock_tools.analyst_cli show|edit|approve|reject`. They are deliberately not MCP tools.

## Setup (VS Code)

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest
python -m examples.demo_agent_calls
```

`.vscode/` enables the Test Explorer and has launch configs for the demo and the analyst CLI.

## Wiring into an agent

Run the MCP server over stdio and point the agent's MCP client at it:

```bash
python -m servers.cases_server        # or: sherlock-cases-server
```

Or, without MCP, call the tools in-process:

```python
from sherlock_tools import tool_definitions, call_tool

tools = tool_definitions()               # [{"name", "description", "input_schema"}, ...]
result = call_tool(name, arguments)      # validates input, returns a JSON-safe dict or {"error": ...}
```

## Configuration

| Env var | Default | Purpose |
|---|---|---|
| `SHERLOCK_DATA_DIR` | `output` | Case packages in `output/cases/`, plus `case_notes.jsonl` and `review_queue.jsonl` |
| `SHERLOCK_REPORT_DIR` | `output` | Reports and `report_history.jsonl` (the agent cannot choose the folder) |

Storage is a local JSON-file store behind the `CaseStore` protocol, so it can be swapped for a database later.
