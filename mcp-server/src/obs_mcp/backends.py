"""Thin, read-only clients for Prometheus and Loki HTTP APIs.

Every call has a hard timeout and returns plain dicts/lists so the MCP layer
can shape and truncate them before anything reaches the model.
"""

from __future__ import annotations

import time
from typing import Any

import httpx


class BackendError(RuntimeError):
    """A query failed in a way the model should be told about."""


class PrometheusClient:
    def __init__(self, base_url: str, timeout_seconds: float, transport: httpx.AsyncBaseTransport | None = None):
        self._base_url = base_url
        self._timeout = timeout_seconds
        self._transport = transport

    async def _get(self, path: str, params: dict[str, Any]) -> Any:
        params = {**params, "timeout": f"{int(self._timeout)}s"}
        try:
            async with httpx.AsyncClient(
                base_url=self._base_url, timeout=self._timeout + 2, transport=self._transport
            ) as client:
                resp = await client.get(path, params=params)
        except httpx.HTTPError as exc:
            raise BackendError(f"Prometheus unreachable: {exc.__class__.__name__}") from exc
        try:
            body = resp.json()
        except ValueError as exc:
            raise BackendError(f"Prometheus returned non-JSON (HTTP {resp.status_code})") from exc
        if resp.status_code != 200 or body.get("status") != "success":
            raise BackendError(f"Prometheus error: {body.get('errorType', resp.status_code)}: {body.get('error', '')}")
        return body["data"]

    async def instant(self, query: str) -> dict[str, Any]:
        return await self._get("/api/v1/query", {"query": query})

    async def range(self, query: str, minutes: int, step_seconds: int) -> dict[str, Any]:
        end = time.time()
        start = end - minutes * 60
        return await self._get(
            "/api/v1/query_range", {"query": query, "start": start, "end": end, "step": step_seconds}
        )


class LokiClient:
    def __init__(self, base_url: str, timeout_seconds: float, transport: httpx.AsyncBaseTransport | None = None):
        self._base_url = base_url
        self._timeout = timeout_seconds
        self._transport = transport

    async def query_range(self, logql: str, minutes: int, limit: int) -> list[tuple[str, dict[str, str], str]]:
        end_ns = time.time_ns()
        start_ns = end_ns - minutes * 60 * 1_000_000_000
        params = {"query": logql, "start": start_ns, "end": end_ns, "limit": limit, "direction": "backward"}
        try:
            async with httpx.AsyncClient(
                base_url=self._base_url, timeout=self._timeout, transport=self._transport
            ) as client:
                resp = await client.get("/loki/api/v1/query_range", params=params)
        except httpx.HTTPError as exc:
            raise BackendError(f"Loki unreachable: {exc.__class__.__name__}") from exc
        if resp.status_code != 200:
            raise BackendError(f"Loki error (HTTP {resp.status_code}): {resp.text[:200]}")
        streams = resp.json().get("data", {}).get("result", [])
        lines: list[tuple[str, dict[str, str], str]] = []
        for stream in streams:
            labels = stream.get("stream", {})
            for ts, line in stream.get("values", []):
                lines.append((ts, labels, line))
        lines.sort(key=lambda item: item[0], reverse=True)
        return lines[:limit]
