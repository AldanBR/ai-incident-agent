"""Evals replay recorded outputs against evals/tool_specs.json; keep that snapshot honest."""

import json
from pathlib import Path

from mcp import Client

SNAPSHOT = Path(__file__).resolve().parents[2] / "evals" / "tool_specs.json"


async def test_eval_tool_snapshot_matches_server(make_server):
    async with Client(make_server(lambda q: {"resultType": "vector", "result": []})) as client:
        live = [
            {"name": t.name, "description": t.description, "input_schema": t.input_schema}
            for t in (await client.list_tools()).tools
        ]
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert live == snapshot, "Tool specs changed: run `python scripts/snapshot_tool_specs.py` and commit the result."
