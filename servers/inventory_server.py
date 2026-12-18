"""Read-only MCP server for Priyal's three tools. Run: python -m servers.inventory_server"""
from __future__ import annotations

import inspect
from typing import Annotated, Any, Callable

# Match the repository's MCPServer API; FastMCP supports older MCP SDKs too.
try:
    from mcp.server.mcpserver import MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as MCPServer

from mcp.types import ToolAnnotations
from pydantic import Field, ValidationError

from sherlock_tools.inventory import (
    ProfileDatasetInput, GetClaimsInventoryInput, GetPendingClaimsInput,
    profile_dataset, get_claims_inventory, get_pending_claims,
)
from sherlock_tools.registry import ToolSpec

# A separate registry keeps cases-server limited to its existing two writer tools.
TOOLS = {
    spec.name: spec
    for spec in (
        ToolSpec("profile_dataset", profile_dataset, ProfileDatasetInput),
        ToolSpec("get_claims_inventory", get_claims_inventory, GetClaimsInventoryInput),
        ToolSpec("get_pending_claims", get_pending_claims, GetPendingClaimsInput),
    )
}

server = MCPServer(
    name="inventory-server",
    instructions="Read-only claims inventory and data quality. Do not interpret unknown or partial data as zero.",
)


def _flat_handler(spec: ToolSpec) -> Callable[..., dict[str, Any]]:
    def handler(**kwargs: Any) -> dict[str, Any]:
        try:
            params = spec.input_model.model_validate({k: v for k, v in kwargs.items() if v is not None})
            return spec.func(params).model_dump(mode="json")
        except ValidationError as exc:
            return {"error": "Invalid arguments.", "details": exc.errors(include_url=False, include_context=False)}
        except (ValueError, OSError) as exc:
            return {"error": str(exc) if isinstance(exc, ValueError) else "Configured dataset could not be read."}

    parameters = [
        inspect.Parameter(
            name, inspect.Parameter.KEYWORD_ONLY,
            annotation=Annotated[field.rebuild_annotation(), Field(description=field.description)],
            default=inspect.Parameter.empty if field.is_required() else field.get_default(call_default_factory=True),
        )
        for name, field in spec.input_model.model_fields.items()
    ]
    handler.__signature__ = inspect.Signature(parameters, return_annotation=dict[str, Any])
    handler.__annotations__ = {p.name: p.annotation for p in parameters} | {"return": dict[str, Any]}
    handler.__name__ = spec.name
    handler.__doc__ = spec.description
    return handler


for _spec in TOOLS.values():
    server.add_tool(
        _flat_handler(_spec),
        name=_spec.name,
        description=_spec.description,
        annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True),
    )


def main():
    server.run("stdio")


if __name__ == "__main__":
    main()
