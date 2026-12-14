"""MCP server: curated, read-only observability tools for the incident agent.

Design notes
- Specific tools first (latency, PHP-FPM saturation, recent errors): they encode
  the right query and return a compact, pre-interpreted answer, which is cheaper
  and less error-prone for the model than writing PromQL from scratch.
- One generic `query_promql` escape hatch, bounded by lookback, size and timeout.
- Every tool is read-only; remediation lives elsewhere, behind its own guardrails.
"""

from __future__ import annotations

import logging
import math
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field

from .backends import BackendError, LokiClient, PrometheusClient
from .changes import changes_logql, parse_change
from .config import Limits, Settings
from .guards import GuardError, check_promql, check_window, step_for

logger = logging.getLogger("obs_mcp")

LATENCY_HIST = "promtail_custom_nginx_request_duration_seconds_bucket"
REQUESTS = "promtail_custom_nginx_requests_total"

LOG_SOURCES: dict[str, str] = {
    "nginx_5xx": '{job="nginx", status=~"5.."}',
    "nginx_error": '{job="nginx_error"}',
    "php": '{job="php"}',
}


def _num(raw: Any) -> float | None:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(value) or math.isinf(value) else round(value, 4)


def _vector(data: dict[str, Any], limits: Limits) -> list[dict[str, Any]]:
    result = data.get("result", [])
    if data.get("resultType") == "scalar":
        return [{"labels": {}, "value": _num(result[1])}]
    return [{"labels": s.get("metric", {}), "value": _num(s.get("value", [0, None])[1])} for s in result][
        : limits.max_series
    ]


def _first_value(data: dict[str, Any]) -> float | None:
    rows = data.get("result", [])
    if data.get("resultType") == "scalar":
        return _num(rows[1])
    return _num(rows[0]["value"][1]) if rows else None


def _summarize_matrix(data: dict[str, Any], limits: Limits) -> dict[str, Any]:
    series = data.get("result", [])
    out = []
    for s in series[: limits.max_series]:
        values = [v for v in (_num(p[1]) for p in s.get("values", [])) if v is not None]
        if not values:
            continue
        out.append(
            {
                "labels": s.get("metric", {}),
                "min": min(values),
                "max": max(values),
                "avg": round(sum(values) / len(values), 4),
                "last": values[-1],
                "points": len(values),
            }
        )
    return {"series": out, "total_series": len(series), "truncated": len(series) > limits.max_series}


def build_server(
    settings: Settings,
    prometheus: PrometheusClient | None = None,
    loki: LokiClient | None = None,
) -> MCPServer:
    limits = settings.limits
    prom = prometheus or PrometheusClient(settings.prometheus_url, limits.timeout_seconds)
    logs = loki or LokiClient(settings.loki_url, limits.timeout_seconds)

    server = MCPServer(
        "observability",
        instructions=(
            "Read-only access to the demo stack's metrics (Prometheus) and logs (Loki). "
            "Prefer the specific tools; use query_promql only when they do not cover the question."
        ),
        version="0.1.0",
    )

    async def instant(query: str) -> dict[str, Any]:
        try:
            return await prom.instant(query)
        except BackendError as exc:
            raise ToolError(str(exc)) from exc

    @server.tool()
    async def get_site_latency(
        window_minutes: Annotated[int, Field(description="Lookback window in minutes", ge=1, le=60)] = 5,
    ) -> dict[str, Any]:
        """Latency percentiles (seconds), request rate and 5xx ratio for the demo site, from Nginx access logs."""
        try:
            check_window(window_minutes, limits)
        except GuardError as exc:
            raise ToolError(str(exc)) from exc
        w = f"{window_minutes}m"
        result: dict[str, Any] = {"window_minutes": window_minutes}
        for q in (0.5, 0.95, 0.99):
            data = await instant(f"histogram_quantile({q}, sum by (le) (rate({LATENCY_HIST}[{w}])))")
            result[f"p{int(q * 100)}_seconds"] = _first_value(data)
        result["requests_per_second"] = _first_value(await instant(f"sum(rate({REQUESTS}[{w}]))"))
        by_status = await instant(f"sum by (status) (rate({REQUESTS}[{w}]))")
        result["requests_per_second_by_status"] = {
            row["labels"].get("status", "?"): row["value"] for row in _vector(by_status, limits)
        }
        total = result["requests_per_second"] or 0
        errors = sum(v or 0 for k, v in result["requests_per_second_by_status"].items() if k.startswith("5"))
        result["error_ratio_5xx"] = round(errors / total, 4) if total else None
        return result

    @server.tool()
    async def get_phpfpm_saturation() -> dict[str, Any]:
        """Current PHP-FPM worker usage per pool: active/idle/total workers, listen queue and max_children hits."""
        metrics = {
            "active": "phpfpm_active_processes",
            "idle": "phpfpm_idle_processes",
            "total": "phpfpm_total_processes",
            "listen_queue": "phpfpm_listen_queue",
            "max_children_reached_total": "phpfpm_max_children_reached",
            "exporter_up": "phpfpm_up",
        }
        pools: dict[str, dict[str, Any]] = {}
        for key, metric in metrics.items():
            for row in _vector(await instant(metric), limits):
                pool = row["labels"].get("pool", "unknown")
                pools.setdefault(pool, {})[key] = row["value"]
        for stats in pools.values():
            total = stats.get("total") or 0
            stats["saturation_ratio"] = round((stats.get("active") or 0) / total, 3) if total else None
            stats["saturated"] = bool((stats["saturation_ratio"] or 0) >= 0.9 or (stats.get("listen_queue") or 0) > 0)
        if not pools:
            raise ToolError("No PHP-FPM metrics found: is phpfpm-exporter up and scraped?")
        return {"pools": pools}

    @server.tool()
    async def get_recent_errors(
        source: Annotated[
            Literal["nginx_5xx", "nginx_error", "php"],
            Field(
                description=(
                    "nginx_5xx: access-log lines with 5xx status; "
                    "nginx_error: Nginx error log; php: PHP-FPM/app error logs"
                )
            ),
        ] = "nginx_5xx",
        minutes: Annotated[int, Field(description="Lookback window in minutes", ge=1, le=60)] = 15,
        limit: Annotated[int, Field(description="Max lines to return", ge=1, le=50)] = 20,
    ) -> dict[str, Any]:
        """Most recent error log lines from Loki for one source, newest first."""
        try:
            check_window(minutes, limits)
        except GuardError as exc:
            raise ToolError(str(exc)) from exc
        limit = min(limit, limits.max_log_lines)
        try:
            lines = await logs.query_range(LOG_SOURCES[source], minutes, limit)
        except BackendError as exc:
            raise ToolError(str(exc)) from exc
        return {
            "source": source,
            "minutes": minutes,
            "count": len(lines),
            "lines": [line[: limits.max_log_line_chars] for _, _, line in lines],
        }

    @server.tool()
    async def get_recent_changes(
        minutes: Annotated[int, Field(description="Lookback window in minutes", ge=1, le=60)] = 60,
        component: Annotated[
            str | None,
            Field(description="Only changes to this component, lowercase, e.g. nginx, php-fpm", max_length=40),
        ] = None,
    ) -> dict[str, Any]:
        """Recent deploys and config changes (newest first). Check this early: most incidents follow a change."""
        try:
            check_window(minutes, limits)
            query = changes_logql(component.lower() if component else None)
            lines = await logs.query_range(query, minutes, limits.max_log_lines)
        except (ValueError, GuardError, BackendError) as exc:  # bad component, window or backend
            raise ToolError(str(exc)) from exc
        changes = [parse_change(ts, line, limits.max_log_line_chars) for ts, _, line in lines]
        return {"minutes": minutes, "component": component, "count": len(changes), "changes": changes}

    @server.tool()
    async def query_promql(
        query: Annotated[
            str, Field(description="PromQL expression. Range selectors are capped at the lookback limit.")
        ],
        window_minutes: Annotated[
            int | None,
            Field(
                description="If set, run a range query over this many minutes and return per-series min/max/avg/last"
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Run a bounded, read-only PromQL query (instant by default, summarized range if window_minutes is set)."""
        try:
            query = check_promql(query, limits)
            if window_minutes is not None:
                check_window(window_minutes, limits)
        except GuardError as exc:
            raise ToolError(str(exc)) from exc
        if window_minutes is None:
            data = await instant(query)
            rows = _vector(data, limits)
            return {
                "query": query,
                "type": "instant",
                "result": rows,
                "truncated": len(data.get("result", [])) > len(rows),
            }
        try:
            data = await prom.range(query, window_minutes, step_for(window_minutes, limits))
        except BackendError as exc:
            raise ToolError(str(exc)) from exc
        return {"query": query, "type": "range", "window_minutes": window_minutes, **_summarize_matrix(data, limits)}

    return server


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = Settings.from_env()
    server = build_server(settings)
    security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=list(settings.allowed_hosts),
        allowed_origins=[f"http://{h}" for h in settings.allowed_hosts],
    )
    logger.info(
        "starting MCP server on %s:%s (prometheus=%s loki=%s)",
        settings.host,
        settings.port,
        settings.prometheus_url,
        settings.loki_url,
    )
    server.run(
        "streamable-http",
        host=settings.host,
        port=settings.port,
        stateless_http=True,
        json_response=True,
        transport_security=security,
    )


if __name__ == "__main__":
    main()
