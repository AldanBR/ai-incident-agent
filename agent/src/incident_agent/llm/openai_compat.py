"""Any OpenAI-compatible Chat Completions API: NVIDIA NIM, GitHub Models, OpenRouter, Groq, vLLM, LiteLLM.

Plain httpx, no SDK: the wire format is small and stable, and one adapter covers
hosted APIs and self-hosted inference servers alike.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import httpx

from .base import LLMResponse, Usage

logger = logging.getLogger(__name__)

_STOP = {"tool_calls": "tool_use", "stop": "end_turn", "length": "max_tokens", "content_filter": "refusal"}
RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_RETRIES = 4
MAX_RETRY_WAIT_SECONDS = 60.0


def to_openai_tools(tool_config: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": t["toolSpec"]["name"],
                "description": t["toolSpec"]["description"],
                "parameters": t["toolSpec"]["inputSchema"]["json"],
            },
        }
        for t in tool_config["tools"]
    ]


def to_openai_messages(system: str, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for message in messages:
        texts = [b["text"] for b in message["content"] if "text" in b]
        calls = [b["toolUse"] for b in message["content"] if "toolUse" in b]
        results = [b["toolResult"] for b in message["content"] if "toolResult" in b]
        if message["role"] == "assistant":
            entry: dict[str, Any] = {"role": "assistant", "content": "\n".join(texts) or None}
            if calls:
                entry["tool_calls"] = [
                    {
                        "id": c["toolUseId"],
                        "type": "function",
                        "function": {"name": c["name"], "arguments": json.dumps(c["input"])},
                    }
                    for c in calls
                ]
            out.append(entry)
            continue
        for res in results:
            text = "\n".join(c.get("text", "") for c in res["content"])
            out.append({"role": "tool", "tool_call_id": res["toolUseId"], "content": text})
        if texts:
            out.append({"role": "user", "content": "\n".join(texts)})
    return out


def _arguments(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw or "{}")
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def from_openai_choice(choice: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    message = choice.get("message") or {}
    blocks: list[dict[str, Any]] = []
    if message.get("content"):
        blocks.append({"text": message["content"]})
    for i, call in enumerate(message.get("tool_calls") or []):
        fn = call.get("function") or {}
        use_id = call.get("id") or f"call-{i}"
        use = {"toolUseId": use_id, "name": fn.get("name", ""), "input": _arguments(fn.get("arguments"))}
        blocks.append({"toolUse": use})
    stop = _STOP.get(choice.get("finish_reason") or "", "other")
    if any("toolUse" in b for b in blocks) and stop != "max_tokens":
        stop = "tool_use"  # some servers report "stop" even when they returned tool calls
    return stop, {"role": "assistant", "content": blocks}


def _retry_after(response: httpx.Response, attempt: int) -> float:
    header = response.headers.get("retry-after", "")
    try:
        wait = float(header)
    except ValueError:
        wait = 2.0 * 2**attempt
    return min(max(wait, 0.0), MAX_RETRY_WAIT_SECONDS)


class OpenAICompatibleProvider:
    name = "openai"

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        max_tokens: int,
        timeout: float = 120.0,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Any = asyncio.sleep,
    ):
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model = model
        self._max_tokens = max_tokens
        self._timeout = timeout
        self._transport = transport
        self._sleep = sleep

    def __repr__(self) -> str:  # never print the key
        return f"OpenAICompatibleProvider(base_url={self._base_url!r}, model={self._model!r})"

    async def converse(
        self, *, system: str, messages: list[dict[str, Any]], tool_config: dict[str, Any]
    ) -> LLMResponse:
        body = {
            "model": self._model,
            "messages": to_openai_messages(system, messages),
            "tools": to_openai_tools(tool_config),
            "tool_choice": "auto",
            "temperature": 0,
            "max_tokens": self._max_tokens,
        }
        data = await self._post(body)
        stop, message = from_openai_choice((data.get("choices") or [{}])[0])
        usage = data.get("usage") or {}
        return LLMResponse(
            stop_reason=stop,
            message=message,
            usage=Usage(int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)),
        )

    async def _post(self, body: dict[str, Any]) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        async with httpx.AsyncClient(
            base_url=self._base_url, timeout=self._timeout, transport=self._transport, headers=headers
        ) as client:
            for attempt in range(MAX_RETRIES + 1):
                resp = await client.post("/chat/completions", json=body)
                if resp.status_code not in RETRY_STATUSES or attempt == MAX_RETRIES:
                    break
                wait = _retry_after(resp, attempt)
                logger.warning("LLM API returned %s; retrying in %.1fs", resp.status_code, wait)
                await self._sleep(wait)
            resp.raise_for_status()
            return resp.json()
