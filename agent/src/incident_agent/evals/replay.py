"""Tool executors for evals: replay recorded MCP outputs, or record live ones.

A recording is what the MCP server answered during a real incident. Replaying
it lets any LLM provider be scored on the *same* evidence, offline, for free
(scripted) or for a few cents (a real model), and without the stack running.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from ..tools import ToolExecutor, ToolOutcome, ToolSpec

NO_RECORDING = "No recorded output for {name}({args}). In this incident the tool returned nothing useful."


def canonical(arguments: dict[str, Any]) -> str:
    return json.dumps(arguments, sort_keys=True, separators=(",", ":"))


def load_specs(raw: list[dict[str, Any]]) -> list[ToolSpec]:
    return [ToolSpec(t["name"], t["description"], t["input_schema"]) for t in raw]


@dataclass
class ReplayTools:
    """Answers tool calls from a case's recordings.

    Lookup order: exact (name, arguments) match, then the first recording for
    that tool name (models phrase arguments differently than the recorder did),
    then an error saying nothing was recorded, so the model has to cope with
    missing evidence the way it would with a flaky backend.
    """

    specs: list[ToolSpec]
    recordings: list[dict[str, Any]]
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    async def list_tools(self) -> list[ToolSpec]:
        return self.specs

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolOutcome:
        self.calls = [*self.calls, (name, arguments)]
        same_tool = [r for r in self.recordings if r["tool"] == name]
        wanted = canonical(arguments)
        exact = next((r for r in same_tool if canonical(r.get("arguments", {})) == wanted), None)
        hit = exact or (same_tool[0] if same_tool else None)
        if hit is None:
            return ToolOutcome(NO_RECORDING.format(name=name, args=wanted), is_error=True)
        output = hit["output"]
        text = output if isinstance(output, str) else json.dumps(output)
        return ToolOutcome(text, is_error=bool(hit.get("is_error", False)))


@dataclass
class RecordingTools:
    """Wraps a live executor and keeps every answer, to turn a real incident into an eval case."""

    inner: ToolExecutor
    recordings: list[dict[str, Any]] = field(default_factory=list)
    specs: list[ToolSpec] = field(default_factory=list)

    async def list_tools(self) -> list[ToolSpec]:
        self.specs = await self.inner.list_tools()
        return self.specs

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolOutcome:
        outcome = await self.inner.call(name, arguments)
        try:
            output: Any = json.loads(outcome.text)
        except ValueError:
            output = outcome.text
        entry = {"tool": name, "arguments": arguments, "output": output, "is_error": outcome.is_error}
        self.recordings = [*self.recordings, entry]
        return outcome
