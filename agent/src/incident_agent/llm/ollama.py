"""Local models through Ollama's /api/chat tool calling. No cloud account needed."""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx

from .base import LLMResponse, Usage


def to_ollama_tools(tool_config: dict[str, Any]) -> list[dict[str, Any]]:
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


def to_ollama_messages(system: str, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [{"role": "system", "content": system}]
    names: dict[str, str] = {}
    for message in messages:
        texts = [b["text"] for b in message["content"] if "text" in b]
        calls = [b["toolUse"] for b in message["content"] if "toolUse" in b]
        results = [b["toolResult"] for b in message["content"] if "toolResult" in b]
        for call in calls:
            names[call["toolUseId"]] = call["name"]
        if message["role"] == "assistant":
            entry: dict[str, Any] = {"role": "assistant", "content": "\n".join(texts)}
            if calls:
                entry["tool_calls"] = [{"function": {"name": c["name"], "arguments": c["input"]}} for c in calls]
            out.append(entry)
            continue
        for res in results:
            text = "\n".join(c.get("text", "") for c in res["content"])
            out.append({"role": "tool", "tool_name": names.get(res["toolUseId"], ""), "content": text})
        if texts:
            out.append({"role": "user", "content": "\n".join(texts)})
    return out


def from_ollama_message(message: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    if message.get("content"):
        blocks.append({"text": message["content"]})
    for call in message.get("tool_calls") or []:
        fn = call.get("function", {})
        args = fn.get("arguments") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                args = {}
        blocks.append(
            {"toolUse": {"toolUseId": f"ollama-{uuid.uuid4().hex[:12]}", "name": fn.get("name", ""), "input": args}}
        )
    stop = "tool_use" if any("toolUse" in b for b in blocks) else "end_turn"
    return stop, {"role": "assistant", "content": blocks}


class OllamaProvider:
    name = "ollama"

    def __init__(
        self,
        host: str,
        model: str,
        timeout: float = 180.0,
        transport: httpx.AsyncBaseTransport | None = None,
        num_ctx: int = 8192,
    ):
        self._host = host
        self._num_ctx = num_ctx
        self._model = model
        self._timeout = timeout
        self._transport = transport

    async def converse(
        self, *, system: str, messages: list[dict[str, Any]], tool_config: dict[str, Any]
    ) -> LLMResponse:
        body = {
            "model": self._model,
            "messages": to_ollama_messages(system, messages),
            "tools": to_ollama_tools(tool_config),
            "stream": False,
            "options": {"temperature": 0, "num_ctx": self._num_ctx},
        }
        async with httpx.AsyncClient(base_url=self._host, timeout=self._timeout, transport=self._transport) as client:
            resp = await client.post("/api/chat", json=body)
            resp.raise_for_status()
        data = resp.json()
        stop, message = from_ollama_message(data.get("message", {}))
        usage = Usage(int(data.get("prompt_eval_count", 0) or 0), int(data.get("eval_count", 0) or 0))
        return LLMResponse(stop_reason=stop, message=message, usage=usage)
