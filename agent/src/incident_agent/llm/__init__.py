"""Pluggable LLM providers. All of them speak Bedrock Converse message shapes."""

from __future__ import annotations

from ..config import Settings
from .base import LLMProvider, LLMResponse


def build_provider(settings: Settings) -> LLMProvider:
    match settings.llm_provider:
        case "anthropic":
            from .anthropic_api import AnthropicProvider

            return AnthropicProvider(settings.anthropic_model, settings.anthropic_effort, settings.max_tokens)
        case "bedrock":
            from .bedrock import BedrockProvider

            return BedrockProvider(settings.bedrock_model_id, settings.aws_region, settings.max_tokens)
        case "ollama":
            from .ollama import OllamaProvider

            return OllamaProvider(settings.ollama_host, settings.ollama_model, num_ctx=settings.ollama_num_ctx)
        case "openai":
            from .openai_compat import OpenAICompatibleProvider

            return OpenAICompatibleProvider(
                settings.openai_base_url, settings.openai_api_key, settings.openai_model, settings.max_tokens
            )
        case "scripted":
            from .scripted import ScriptedProvider

            return ScriptedProvider()
    raise ValueError(f"unknown LLM provider {settings.llm_provider!r}")


__all__ = ["LLMProvider", "LLMResponse", "build_provider"]
