"""Scripted provider + real MCP client/server (in-process) + Pydantic validation, per alert type."""

import json

import pytest
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from incident_agent.investigator import investigate
from incident_agent.llm.scripted import PLAYBOOKS, ScriptedProvider, _change_lead
from incident_agent.prompts import alert_prompt
from incident_agent.tools import MCPToolExecutor
from tests.conftest import make_alert


def fake_observability_server() -> MCPServer:
    server = MCPServer("fake-observability")

    @server.tool()
    async def get_site_latency(window_minutes: int = 5) -> dict:
        """Latency."""
        return {"p95_seconds": 3.2, "error_ratio_5xx": 0.45}

    @server.tool()
    async def get_phpfpm_saturation() -> dict:
        """Saturation."""
        return {"pools": {"www": {"active": 4, "total": 4, "listen_queue": 9, "saturated": True}}}

    @server.tool()
    async def get_recent_errors(source: str = "nginx_5xx", minutes: int = 15, limit: int = 20) -> dict:
        """Errors."""
        return {"source": source, "lines": ["connect() failed (111: Connection refused) while connecting to upstream"]}

    @server.tool()
    async def get_recent_changes(minutes: int = 60, component: str | None = None) -> dict:
        """Changes."""
        return {
            "count": 1,
            "changes": [
                {
                    "time": "2026-12-03T09:59:20+00:00",
                    "type": "config_change",
                    "component": "nginx",
                    "summary": "upstream php-fpm:9000 -> php-fpm:9999",
                }
            ],
        }

    @server.tool()
    async def query_promql(query: str, window_minutes: int | None = None) -> dict:
        """PromQL."""
        return {"query": query, "series": [{"labels": {}, "last": 0.04}]}

    return server


@pytest.mark.parametrize("alertname", [*PLAYBOOKS, "SomethingNew"])
async def test_scripted_provider_produces_valid_diagnosis(alertname):
    async with MCPToolExecutor(fake_observability_server()) as tools:
        result = await investigate(make_alert(alertname), ScriptedProvider(), tools, max_steps=4)

    assert not result.inconclusive
    assert result.steps == 2
    assert result.tool_calls  # it really went through MCP
    assert result.tool_calls[0] == "get_recent_changes"


async def test_scripted_5xx_points_at_upstream():
    async with MCPToolExecutor(fake_observability_server()) as tools:
        result = await investigate(make_alert("High5xxRate"), ScriptedProvider(), tools, max_steps=4)
    assert "upstream" in result.diagnosis.probable_cause
    assert "config_change" in result.diagnosis.probable_cause  # correlated with the change
    assert result.diagnosis.confidence == 0.8
    assert result.diagnosis.suggested_runbook.value == "reload_nginx_last_good_config"


async def test_scripted_does_not_blame_unrelated_changes():
    async with MCPToolExecutor(fake_observability_server()) as tools:
        result = await investigate(make_alert("DiskAlmostFull"), ScriptedProvider(), tools, max_steps=4)
    assert "config_change" not in result.diagnosis.probable_cause
    assert result.diagnosis.confidence == 0.6


async def test_scripted_lowers_confidence_when_tools_fail():
    server = MCPServer("broken")

    @server.tool()
    async def get_phpfpm_saturation() -> dict:
        """Saturation."""
        raise ToolError("Prometheus unreachable")

    async with MCPToolExecutor(server) as tools:
        result = await investigate(make_alert("PhpFpmSaturated"), ScriptedProvider(), tools, max_steps=4)
    assert result.diagnosis.confidence == 0.1
    assert "no data" in result.diagnosis.summary


def lead_history(change_time: str) -> list[dict]:
    changes = {"changes": [{"time": change_time, "type": "config_change", "component": "nginx"}]}
    use = {"toolUse": {"toolUseId": "c", "name": "get_recent_changes", "input": {}}}
    result = {"toolResult": {"toolUseId": "c", "content": [{"text": json.dumps(changes)}]}}
    return [
        {"role": "user", "content": [{"text": alert_prompt(make_alert("High5xxRate"))}]},
        {"role": "assistant", "content": [use]},
        {"role": "user", "content": [result]},
    ]


def test_scripted_change_lead_requires_a_change_shortly_before_the_alert():
    # make_alert starts at 2026-12-03T10:00:00Z; the lead window is 15 minutes.
    assert _change_lead(lead_history("2026-12-03T09:59:20+00:00"), "High5xxRate") is not None
    assert _change_lead(lead_history("2026-12-03T09:20:00+00:00"), "High5xxRate") is None
    assert _change_lead(lead_history("2026-12-03T10:05:00+00:00"), "High5xxRate") is None
    assert _change_lead(lead_history("not a time"), "High5xxRate") is None
    assert _change_lead(lead_history("2026-12-03T09:59:20+00:00"), "DiskAlmostFull") is None
