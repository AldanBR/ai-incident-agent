"""Write evals/tool_specs.json from the MCP server's live tool list.

Evals replay recorded tool *outputs*, but the model must see the real tool
*schemas*. Re-run this after changing a tool; mcp-server's test suite fails
while the snapshot is stale.

    python scripts/snapshot_tool_specs.py
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from mcp import Client

from obs_mcp.config import Settings
from obs_mcp.server import build_server

OUT = Path(__file__).resolve().parent.parent / "evals" / "tool_specs.json"


async def snapshot() -> list[dict]:
    async with Client(build_server(Settings.from_env())) as client:
        tools = (await client.list_tools()).tools
    return [{"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in tools]


if __name__ == "__main__":
    OUT.write_text(json.dumps(asyncio.run(snapshot()), indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {OUT}")  # noqa: T201
