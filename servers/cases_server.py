"""cases-server: the MCP server for case actions and reports (stdio).

The only writer in the architecture. It exposes two tools to the agent's MCP
client, and nothing else:

* ``propose_case_action``: builds the case package and stops at the approval gate.
* ``generate_report``: writes the Excel or PDF report to ``output/``.

The analyst's approve, edit and reject steps are not tools on this server.
The front door (``app.py`` / ``chat.py``) calls them directly from
``sherlock_tools`` once the agent loop pauses at the approval gate.

Run:  python -m servers.cases_server
"""

from __future__ import annotations

import inspect
from typing import Annotated, Any, Callable

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from sherlock_tools.registry import TOOLS, ToolSpec, call_tool

server = MCPServer(
    name="cases-server",
    instructions=(
        "Case actions and reports for Sherlock-Claims. propose_case_action never saves a case note or "
        "review-queue entry: an analyst must approve it outside the agent. Reports are draft risk indicators."
    ),
)


def _flat_handler(spec: ToolSpec) -> Callable[..., dict[str, Any]]:
    """A handler whose signature is the tool's input fields, so the MCP schema is flat."""

    def handler(**kwargs: Any) -> dict[str, Any]:
        args = {k: v for k, v in kwargs.items() if v is not None}
        return call_tool(spec.name, args)

    params = [
        inspect.Parameter(
            name,
            inspect.Parameter.KEYWORD_ONLY,
            annotation=Annotated[field.annotation, Field(description=field.description)],
            default=inspect.Parameter.empty if field.is_required() else None,
        )
        for name, field in spec.input_model.model_fields.items()
    ]
    handler.__signature__ = inspect.Signature(params, return_annotation=dict[str, Any])  # type: ignore[attr-defined]
    handler.__annotations__ = {p.name: p.annotation for p in params} | {"return": dict[str, Any]}
    handler.__name__ = spec.name
    handler.__doc__ = spec.description
    return handler


for _spec in TOOLS.values():
    server.add_tool(
        _flat_handler(_spec),
        name=_spec.name,
        description=_spec.description,
        annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False),
    )


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
