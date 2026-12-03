"""Scripted provider + real MCP client/server (in-process) + Pydantic validation, per alert type."""

import pytest
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from incident_agent.investigator import investigate
from incident_agent.llm.scripted import PLAYBOOKS, ScriptedProvider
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
    assert result.diagnosis.evidence[0].source in {
        "get_site_latency",
        "get_phpfpm_saturation",
        "get_recent_errors",
        "query_promql",
    }


async def test_scripted_5xx_points_at_upstream():
    async with MCPToolExecutor(fake_observability_server()) as tools:
        result = await investigate(make_alert("High5xxRate"), ScriptedProvider(), tools, max_steps=4)
    assert "upstream" in result.diagnosis.probable_cause
    assert result.diagnosis.suggested_runbook.value == "reload_nginx_last_good_config"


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
