"""Amazon Bedrock via the Converse API: the agent's native message format."""

from __future__ import annotations

import asyncio
from typing import Any

from .base import LLMResponse, Usage, public

_STOP = {"tool_use": "tool_use", "end_turn": "end_turn", "max_tokens": "max_tokens", "guardrail_intervened": "refusal"}


class BedrockProvider:
    name = "bedrock"

    def __init__(self, model_id: str, region: str, max_tokens: int, client: Any = None):
        if client is None:
            import boto3  # optional dependency: pip install incident-agent[bedrock]

            client = boto3.client("bedrock-runtime", region_name=region)
        self._client = client
        self._model_id = model_id
        self._max_tokens = max_tokens

    async def converse(
        self, *, system: str, messages: list[dict[str, Any]], tool_config: dict[str, Any]
    ) -> LLMResponse:
        response = await asyncio.to_thread(
            self._client.converse,
            modelId=self._model_id,
            system=[{"text": system}],
            messages=[public(m) for m in messages],
            toolConfig=tool_config,
            inferenceConfig={"maxTokens": self._max_tokens},
        )
        message = response["output"]["message"]
        usage = response.get("usage") or {}
        return LLMResponse(
            stop_reason=_STOP.get(response.get("stopReason", ""), "other"),
            message=message,
            usage=Usage(int(usage.get("inputTokens", 0)), int(usage.get("outputTokens", 0))),
        )
