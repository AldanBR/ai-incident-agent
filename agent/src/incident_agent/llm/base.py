from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0

    def __add__(self, other: Usage) -> Usage:
        return Usage(self.input_tokens + other.input_tokens, self.output_tokens + other.output_tokens)


@dataclass(frozen=True)
class LLMResponse:
    """One model turn, normalized to Bedrock Converse shapes.

    stop_reason is one of: tool_use, end_turn, max_tokens, refusal, other.
    message is {"role": "assistant", "content": [...Converse blocks...]}; it may
    carry a private "_native" key a provider needs to replay its own turn
    verbatim (e.g. Anthropic thinking blocks). Keys starting with "_" never
    leave the provider that wrote them.
    """

    stop_reason: str
    message: dict[str, Any]
    usage: Usage = field(default_factory=Usage)


class LLMProvider(Protocol):
    name: str

    async def converse(
        self, *, system: str, messages: list[dict[str, Any]], tool_config: dict[str, Any]
    ) -> LLMResponse: ...


def public(message: dict[str, Any]) -> dict[str, Any]:
    """Drop provider-private keys before sending a message to another provider."""
    return {k: v for k, v in message.items() if not k.startswith("_")}


def text_of(message: dict[str, Any]) -> str:
    return "\n".join(block["text"] for block in message.get("content", []) if "text" in block)
