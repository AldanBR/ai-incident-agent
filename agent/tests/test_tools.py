import json

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from incident_agent.tools import (
    MCPToolExecutor,
    ToolSpec,
    inline_refs,
    submit_diagnosis_spec,
    to_tool_config,
    truncate,
)


def test_to_tool_config_matches_bedrock_converse_shape():
    spec = ToolSpec("get_x", "Gets x", {"type": "object", "properties": {"a": {"type": "integer"}}})
    assert to_tool_config([spec]) == {
        "tools": [
            {
                "toolSpec": {
                    "name": "get_x",
                    "description": "Gets x",
                    "inputSchema": {"json": {"type": "object", "properties": {"a": {"type": "integer"}}}},
                }
            }
        ]
    }


def test_submit_schema_is_self_contained():
    schema = submit_diagnosis_spec().input_schema
    text = json.dumps(schema)
    assert "$ref" not in text and "$defs" not in text
    assert schema["properties"]["severity"]["enum"] == ["critical", "high", "medium", "low"]
    assert "restart_phpfpm" in text


def test_inline_refs_keeps_sibling_keys():
    schema = {"$defs": {"A": {"type": "string"}}, "properties": {"x": {"$ref": "#/$defs/A", "description": "d"}}}
    assert inline_refs(schema) == {"properties": {"x": {"type": "string", "description": "d"}}}


def test_truncate():
    assert truncate("abc", 10) == "abc"
    assert truncate("a" * 20, 10).startswith("a" * 10 + "\n...[truncated 10")


async def test_mcp_executor_against_in_process_server():
    server = MCPServer("test")

    @server.tool()
    async def get_site_latency(window_minutes: int = 5) -> dict:
        """Latency."""
        return {"p95_seconds": 2.5, "window": window_minutes}

    @server.tool()
    async def broken() -> str:
        """Always fails."""
        raise ToolError("backend down")

    async with MCPToolExecutor(server) as tools:
        specs = await tools.list_tools()
        ok = await tools.call("get_site_latency", {"window_minutes": 10})
        bad = await tools.call("broken", {})

    by_name = {s.name: s for s in specs}
    assert by_name["get_site_latency"].input_schema["properties"]["window_minutes"]["type"] == "integer"
    assert json.loads(ok.text) == {"p95_seconds": 2.5, "window": 10}
    assert not ok.is_error
    assert bad.is_error and "backend down" in bad.text
