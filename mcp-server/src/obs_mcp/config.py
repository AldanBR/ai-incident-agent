"""Runtime configuration, read once from the environment."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc
    if value <= 0:
        raise ValueError(f"{name} must be positive, got {value}")
    return value


@dataclass(frozen=True)
class Limits:
    """Guardrails applied to every query the model can trigger."""

    max_window_minutes: int = 60
    max_query_chars: int = 500
    max_series: int = 20
    max_points_per_series: int = 120
    max_log_lines: int = 50
    max_log_line_chars: int = 400
    timeout_seconds: float = 10.0


@dataclass(frozen=True)
class Settings:
    prometheus_url: str = "http://localhost:9090"
    loki_url: str = "http://localhost:3100"
    host: str = "0.0.0.0"  # noqa: S104 - container-internal; compose publishes on 127.0.0.1 only
    port: int = 8000
    allowed_hosts: tuple[str, ...] = ("mcp-server:*", "localhost:*", "127.0.0.1:*")
    limits: Limits = field(default_factory=Limits)

    @classmethod
    def from_env(cls) -> Settings:
        limits = Limits(
            max_window_minutes=_int_env("MCP_MAX_WINDOW_MINUTES", 60),
            max_series=_int_env("MCP_MAX_SERIES", 20),
            max_log_lines=_int_env("MCP_MAX_LOG_LINES", 50),
            timeout_seconds=float(_int_env("MCP_QUERY_TIMEOUT_SECONDS", 10)),
        )
        hosts = os.getenv("MCP_ALLOWED_HOSTS")
        return cls(
            prometheus_url=os.getenv("PROMETHEUS_URL", cls.prometheus_url).rstrip("/"),
            loki_url=os.getenv("LOKI_URL", cls.loki_url).rstrip("/"),
            host=os.getenv("MCP_HOST", cls.host),
            port=_int_env("MCP_PORT", cls.port),
            allowed_hosts=tuple(h.strip() for h in hosts.split(",")) if hosts else cls.allowed_hosts,
            limits=limits,
        )
