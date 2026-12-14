"""Claude via the Anthropic API, adapted from Converse shapes."""

from __future__ import annotations

from typing import Any

from .base import LLMResponse, Usage

_STOP = {"tool_use": "tool_use", "end_turn": "end_turn", "max_tokens": "max_tokens", "refusal": "refusal"}


def to_anthropic_tools(tool_config: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "name": t["toolSpec"]["name"],
            "description": t["toolSpec"]["description"],
            "input_schema": t["toolSpec"]["inputSchema"]["json"],
        }
        for t in tool_config["tools"]
    ]


def _block_to_anthropic(block: dict[str, Any]) -> dict[str, Any] | None:
    if "text" in block:
        return {"type": "text", "text": block["text"]}
    if "toolUse" in block:
        use = block["toolUse"]
        return {"type": "tool_use", "id": use["toolUseId"], "name": use["name"], "input": use["input"]}
    if "toolResult" in block:
        res = block["toolResult"]
        text = "\n".join(c.get("text", "") for c in res["content"])
        return {
            "type": "tool_result",
            "tool_use_id": res["toolUseId"],
            "content": text,
            "is_error": res.get("status") == "error",
        }
    return None


def to_anthropic_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for message in messages:
        # Replay our own assistant turns verbatim so thinking blocks survive.
        content = message.get("_native") or [
            b for b in (_block_to_anthropic(block) for block in message["content"]) if b is not None
        ]
        out.append({"role": message["role"], "content": content})
    return out


def from_anthropic_content(content: list[Any]) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    for block in content:
        if block.type == "text" and block.text:
            blocks.append({"text": block.text})
        elif block.type == "tool_use":
            blocks.append({"toolUse": {"toolUseId": block.id, "name": block.name, "input": block.input}})
    return blocks


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, model: str, effort: str, max_tokens: int, client: Any = None):
        if client is None:
            from anthropic import AsyncAnthropic  # optional dependency: incident-agent[anthropic]

            client = AsyncAnthropic()
        self._client = client
        self._model = model
        self._effort = effort
        self._max_tokens = max_tokens

    async def converse(
        self, *, system: str, messages: list[dict[str, Any]], tool_config: dict[str, Any]
    ) -> LLMResponse:
        response = await self._client.beta.messages.create(
            model=self._model,
            max_tokens=self._max_tokens,
            system=system,
            messages=to_anthropic_messages(messages),
            tools=to_anthropic_tools(tool_config),
            output_config={"effort": self._effort},
            # Server-side fallback: if the model declines on policy grounds, the
            # API retries on its default fallback model inside the same call.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        message = {
            "role": "assistant",
            "content": from_anthropic_content(response.content),
            "_native": list(response.content),
        }
        usage = getattr(response, "usage", None)
        return LLMResponse(
            stop_reason=_STOP.get(response.stop_reason or "", "other"),
            message=message,
            usage=Usage(int(getattr(usage, "input_tokens", 0) or 0), int(getattr(usage, "output_tokens", 0) or 0)),
        )
