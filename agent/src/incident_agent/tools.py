"""Tool plumbing: MCP tools in, Bedrock Converse `toolConfig` out.

The agent speaks Bedrock Converse internally (messages, toolUse, toolResult);
every LLM provider adapts *from* that shape. MCP is the only way the agent
can observe the system, so swapping the MCP server swaps the agent's senses.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any, Protocol

from mcp import Client

from .models import Diagnosis

SUBMIT_TOOL = "submit_diagnosis"
MAX_TOOL_RESULT_CHARS = 6000


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class ToolOutcome:
    text: str
    is_error: bool = False


class ToolExecutor(Protocol):
    async def list_tools(self) -> list[ToolSpec]: ...

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolOutcome: ...


class MCPToolExecutor:
    """Async context manager: one MCP client session per investigation."""

    def __init__(self, server: Any, read_timeout_seconds: float = 30.0):
        # `server` is a URL in production; tests pass an in-process MCPServer.
        self._client = Client(server, read_timeout_seconds=read_timeout_seconds)

    async def __aenter__(self) -> MCPToolExecutor:
        await self._client.__aenter__()
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        await self._client.__aexit__(*exc_info)

    async def list_tools(self) -> list[ToolSpec]:
        result = await self._client.list_tools()
        return [ToolSpec(t.name, t.description or t.name, dict(t.input_schema)) for t in result.tools]

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolOutcome:
        result = await self._client.call_tool(name, arguments)
        text = "\n".join(getattr(block, "text", "") for block in result.content if getattr(block, "text", None))
        return ToolOutcome(text=truncate(text or "(empty result)"), is_error=bool(result.is_error))


def truncate(text: str, limit: int = MAX_TOOL_RESULT_CHARS) -> str:
    return text if len(text) <= limit else text[:limit] + f"\n...[truncated {len(text) - limit} chars]"


def inline_refs(schema: dict[str, Any]) -> dict[str, Any]:
    """Resolve local `$ref`s so every provider gets a flat, self-contained schema."""
    defs = schema.get("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                target = defs[node["$ref"].split("/")[-1]]
                merged = {**resolve(target), **{k: v for k, v in node.items() if k != "$ref"}}
                return merged
            return {k: resolve(v) for k, v in node.items() if k != "$defs"}
        if isinstance(node, list):
            return [resolve(item) for item in node]
        return node

    return resolve(copy.deepcopy(schema))


def submit_diagnosis_spec() -> ToolSpec:
    return ToolSpec(
        name=SUBMIT_TOOL,
        description=(
            "Submit the final incident diagnosis. Call exactly once, after gathering evidence. "
            "The input is validated; if it is rejected, fix the reported fields and call again."
        ),
        input_schema=inline_refs(Diagnosis.model_json_schema()),
    )


def to_tool_config(specs: list[ToolSpec]) -> dict[str, Any]:
    """Convert tool specs (e.g. from MCP `list_tools()`) to Bedrock Converse `toolConfig`."""
    return {
        "tools": [
            {"toolSpec": {"name": s.name, "description": s.description, "inputSchema": {"json": s.input_schema}}}
            for s in specs
        ]
    }


def tool_uses(message: dict[str, Any]) -> list[dict[str, Any]]:
    return [block["toolUse"] for block in message.get("content", []) if "toolUse" in block]


def tool_result(tool_use_id: str, outcome: ToolOutcome) -> dict[str, Any]:
    return {
        "toolResult": {
            "toolUseId": tool_use_id,
            "content": [{"text": outcome.text}],
            "status": "error" if outcome.is_error else "success",
        }
    }
