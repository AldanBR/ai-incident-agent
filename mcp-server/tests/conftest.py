from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from obs_mcp.backends import LokiClient, PrometheusClient
from obs_mcp.config import Settings
from obs_mcp.server import build_server

PromHandler = Callable[[str], dict[str, Any]]


def vector(*rows: tuple[dict[str, str], float]) -> dict[str, Any]:
    return {
        "status": "success",
        "data": {"resultType": "vector", "result": [{"metric": m, "value": [0, str(v)]} for m, v in rows]},
    }


def prom_transport(handler: PromHandler, seen: list[str] | None = None) -> httpx.MockTransport:
    def respond(request: httpx.Request) -> httpx.Response:
        query = request.url.params.get("query", "")
        if seen is not None:
            seen.append(query)
        return httpx.Response(200, json=handler(query))

    return httpx.MockTransport(respond)


def loki_transport(lines: list[str], seen: list[str] | None = None) -> httpx.MockTransport:
    def respond(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request.url.params.get("query", ""))
        values = [[str(1_700_000_000_000_000_000 + i), line] for i, line in enumerate(lines)]
        return httpx.Response(200, json={"data": {"result": [{"stream": {"job": "nginx"}, "values": values}]}})

    return httpx.MockTransport(respond)


@pytest.fixture
def make_server():
    def _make(
        prom_handler: PromHandler,
        log_lines: list[str] | None = None,
        seen: list[str] | None = None,
        loki_seen: list[str] | None = None,
    ):
        settings = Settings()
        prom = PrometheusClient("http://prom", 5, transport=prom_transport(prom_handler, seen))
        loki = LokiClient("http://loki", 5, transport=loki_transport(log_lines or [], loki_seen))
        return build_server(settings, prom, loki)

    return _make


def payload(result) -> dict[str, Any]:
    """Decode the JSON text content of a CallToolResult."""
    return json.loads(result.content[0].text)
