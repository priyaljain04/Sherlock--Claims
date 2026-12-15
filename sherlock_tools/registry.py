"""Agent-facing tool registry.

``tool_definitions()`` returns the tool list in the shape LLM APIs expect
(``name``, ``description``, ``input_schema``). ``call_tool()`` validates raw
arguments from the model, runs the tool and returns a JSON-safe dict. Neither
contains an agent loop: wire them into whichever loop or framework you use.

Only ``propose_case_action`` and ``generate_report`` are exposed. The analyst
approval step (``record_analyst_decision``) is intentionally absent.
"""

from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import Any, Callable, Optional

from pydantic import BaseModel, ValidationError

from .cases import propose_case_action
from .reporting import generate_report
from .schemas import GenerateReportInput, ProposeCaseActionInput
from .store import CaseNotFoundError, CaseStore


@dataclass(frozen=True)
class ToolSpec:
    name: str
    func: Callable[..., BaseModel]
    input_model: type[BaseModel]

    @property
    def description(self) -> str:
        return inspect.cleandoc(self.func.__doc__ or "")

    def definition(self) -> dict[str, Any]:
        schema = self.input_model.model_json_schema()
        schema.pop("title", None)
        return {"name": self.name, "description": self.description, "input_schema": schema}


TOOLS: dict[str, ToolSpec] = {
    spec.name: spec
    for spec in (
        ToolSpec("propose_case_action", propose_case_action, ProposeCaseActionInput),
        ToolSpec("generate_report", generate_report, GenerateReportInput),
    )
}


def tool_definitions() -> list[dict[str, Any]]:
    """Tool definitions for an LLM API (Anthropic ``tools=`` format).

    For OpenAI-style function calling wrap each as
    ``{"type": "function", "function": {"name", "description", "parameters": input_schema}}``.
    """
    return [spec.definition() for spec in TOOLS.values()]


def call_tool(name: str, arguments: dict[str, Any], store: Optional[CaseStore] = None) -> dict[str, Any]:
    """Validate ``arguments`` and run the named tool.

    Returns the tool output as a JSON-safe dict, or ``{"error": ...}`` with a
    message the model can act on. It does not raise for bad model input.
    """
    spec = TOOLS.get(name)
    if spec is None:
        return {"error": f"Unknown tool '{name}'. Available: {', '.join(TOOLS)}."}
    try:
        params = spec.input_model.model_validate(arguments)
    except ValidationError as exc:
        return {"error": "Invalid arguments.", "details": exc.errors(include_url=False, include_context=False)}
    try:
        result = spec.func(params, store=store)
    except CaseNotFoundError as exc:
        return {"error": f"Case not found: {exc.args[0]}"}
    return result.model_dump(mode="json")
