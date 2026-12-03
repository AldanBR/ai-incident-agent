from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from incident_agent.llm.base import LLMResponse
from incident_agent.models import Alert
from incident_agent.tools import ToolOutcome, ToolSpec


def make_alert(name: str = "PhpFpmSaturated", status: str = "firing", fingerprint: str = "abc123") -> Alert:
    return Alert.model_validate(
        {
            "status": status,
            "labels": {"alertname": name, "severity": "critical", "service": "demo-app"},
            "annotations": {"summary": f"{name} is firing"},
            "startsAt": "2026-12-03T10:00:00Z",
            "fingerprint": fingerprint,
        }
    )


def webhook(*alerts: Alert) -> dict[str, Any]:
    return {
        "version": "4",
        "status": "firing",
        "receiver": "incident-agent",
        "alerts": [a.model_dump(by_alias=True, mode="json") for a in alerts],
    }


VALID_DIAGNOSIS = {
    "summary": "PHP-FPM pool exhausted.",
    "probable_cause": "Slow downstream calls keep all 4 workers busy.",
    "confidence": 0.8,
    "severity": "high",
    "evidence": [{"source": "get_phpfpm_saturation", "finding": "4/4 active, listen queue 7"}],
    "recommended_actions": ["Find the slow dependency."],
    "suggested_runbook": "restart_phpfpm",
    "needs_human": True,
}


def tool_use(name: str, args: dict[str, Any], use_id: str = "t1") -> dict[str, Any]:
    return {"toolUse": {"toolUseId": use_id, "name": name, "input": args}}


def turn(*blocks: dict[str, Any], stop: str = "tool_use") -> LLMResponse:
    return LLMResponse(stop_reason=stop, message={"role": "assistant", "content": list(blocks)})


class SequenceProvider:
    """Returns pre-recorded turns in order and records what it was sent."""

    name = "sequence"

    def __init__(self, turns: list[LLMResponse]):
        self._turns = list(turns)
        self.calls: list[list[dict[str, Any]]] = []
        self.tool_configs: list[dict[str, Any]] = []

    async def converse(self, *, system, messages, tool_config):
        self.calls.append(list(messages))
        self.tool_configs.append(tool_config)
        return self._turns.pop(0) if self._turns else turn({"text": "thinking..."}, stop="end_turn")


class FakeTools:
    def __init__(self, handlers: dict[str, Callable[[dict[str, Any]], ToolOutcome]] | None = None):
        self.handlers = handlers or {"get_phpfpm_saturation": lambda a: ToolOutcome('{"active": 4, "total": 4}')}
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    async def list_tools(self):
        return [ToolSpec(n, f"{n} tool", {"type": "object", "properties": {}}) for n in self.handlers]

    async def call(self, name, arguments):
        self.calls.append((name, arguments))
        return self.handlers[name](arguments)


@pytest.fixture
def alert() -> Alert:
    return make_alert()
