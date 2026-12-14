"""Agent configuration, read once from the environment and validated at startup."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

PROVIDERS = ("scripted", "anthropic", "bedrock", "ollama", "openai")


def _int(name: str, default: int, minimum: int = 1) -> int:
    raw = os.getenv(name, "")
    if raw == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc
    if value < minimum:
        raise ValueError(f"{name} must be >= {minimum}, got {value}")
    return value


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if raw == "":
        return default
    return raw in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    llm_provider: str = "scripted"
    max_steps: int = 8
    alertmanager_url: str = "http://localhost:9093"
    mcp_server_url: str = "http://localhost:8000/mcp"
    discord_webhook_url: str = ""
    dedupe_ttl_seconds: int = 900
    revalidate_alerts: bool = True
    worker_concurrency: int = 2
    # Provider-specific
    anthropic_model: str = "claude-opus-5-5"
    anthropic_effort: str = "medium"
    bedrock_model_id: str = "anthropic.claude-opus-5-5"
    aws_region: str = "us-east-1"
    ollama_host: str = "http://host.docker.internal:11434"
    ollama_model: str = "qwen2.5:7b-instruct"
    # Ollama's default context (4096) silently truncates long investigations.
    ollama_num_ctx: int = 8192
    # Any OpenAI-compatible endpoint (NVIDIA NIM, GitHub Models, OpenRouter, vLLM, LiteLLM).
    openai_base_url: str = "https://integrate.api.nvidia.com/v1"
    openai_model: str = ""
    openai_api_key: str = field(default="", repr=False)
    max_tokens: int = 4096
    http_port: int = 8080

    @classmethod
    def from_env(cls) -> Settings:
        provider = os.getenv("LLM_PROVIDER", cls.llm_provider).strip().lower()
        if provider not in PROVIDERS:
            raise ValueError(f"LLM_PROVIDER must be one of {PROVIDERS}, got {provider!r}")
        if provider == "openai" and not os.getenv("OPENAI_MODEL"):
            raise ValueError("LLM_PROVIDER=openai needs OPENAI_MODEL (and usually OPENAI_API_KEY, OPENAI_BASE_URL)")
        return cls(
            llm_provider=provider,
            max_steps=_int("MAX_STEPS", cls.max_steps),
            alertmanager_url=os.getenv("ALERTMANAGER_URL", cls.alertmanager_url).rstrip("/"),
            mcp_server_url=os.getenv("MCP_SERVER_URL", cls.mcp_server_url),
            discord_webhook_url=os.getenv("DISCORD_WEBHOOK_URL", "").strip(),
            dedupe_ttl_seconds=_int("DEDUPE_TTL_SECONDS", cls.dedupe_ttl_seconds, minimum=0),
            revalidate_alerts=_bool("REVALIDATE_ALERTS", cls.revalidate_alerts),
            worker_concurrency=_int("WORKER_CONCURRENCY", cls.worker_concurrency),
            anthropic_model=os.getenv("ANTHROPIC_MODEL", cls.anthropic_model),
            anthropic_effort=os.getenv("ANTHROPIC_EFFORT", cls.anthropic_effort),
            bedrock_model_id=os.getenv("BEDROCK_MODEL_ID", cls.bedrock_model_id),
            aws_region=os.getenv("AWS_REGION", cls.aws_region),
            ollama_host=os.getenv("OLLAMA_HOST", cls.ollama_host).rstrip("/"),
            ollama_model=os.getenv("OLLAMA_MODEL", cls.ollama_model),
            ollama_num_ctx=_int("OLLAMA_NUM_CTX", cls.ollama_num_ctx),
            openai_base_url=os.getenv("OPENAI_BASE_URL", cls.openai_base_url).rstrip("/"),
            openai_model=os.getenv("OPENAI_MODEL", cls.openai_model),
            openai_api_key=os.getenv("OPENAI_API_KEY", ""),
            max_tokens=_int("LLM_MAX_TOKENS", cls.max_tokens),
            http_port=_int("HTTP_PORT", cls.http_port),
        )
