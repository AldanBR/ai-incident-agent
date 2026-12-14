import json

import httpx
import pytest

from incident_agent.config import Settings
from incident_agent.llm import build_provider
from incident_agent.llm.openai_compat import (
    OpenAICompatibleProvider,
    from_openai_choice,
    to_openai_messages,
    to_openai_tools,
)

TOOL_CONFIG = {
    "tools": [{"toolSpec": {"name": "get_x", "description": "x", "inputSchema": {"json": {"type": "object"}}}}]
}
HISTORY = [
    {"role": "user", "content": [{"text": "alert"}]},
    {
        "role": "assistant",
        "content": [{"text": "checking"}, {"toolUse": {"toolUseId": "call_1", "name": "get_x", "input": {"a": 1}}}],
    },
    {"role": "user", "content": [{"toolResult": {"toolUseId": "call_1", "content": [{"text": "42"}]}}]},
]


def test_messages_and_tools_translate_to_chat_completions():
    out = to_openai_messages("sys", HISTORY)
    assert out[0] == {"role": "system", "content": "sys"}
    assert out[1] == {"role": "user", "content": "alert"}
    call = out[2]["tool_calls"][0]
    assert call["id"] == "call_1" and json.loads(call["function"]["arguments"]) == {"a": 1}
    assert out[3] == {"role": "tool", "tool_call_id": "call_1", "content": "42"}
    assert to_openai_tools(TOOL_CONFIG)[0]["function"]["name"] == "get_x"


def test_choice_parsing_handles_strings_bad_json_and_stop_quirks():
    stop, msg = from_openai_choice(
        {
            "finish_reason": "stop",  # some servers say stop even with tool calls
            "message": {
                "content": "looking",
                "tool_calls": [
                    {"id": "c1", "function": {"name": "get_x", "arguments": '{"a": 2}'}},
                    {"function": {"name": "get_y", "arguments": "not json"}},
                ],
            },
        }
    )
    assert stop == "tool_use"
    assert msg["content"][1]["toolUse"] == {"toolUseId": "c1", "name": "get_x", "input": {"a": 2}}
    assert msg["content"][2]["toolUse"]["input"] == {} and msg["content"][2]["toolUse"]["toolUseId"] == "call-1"
    assert from_openai_choice({"finish_reason": "length", "message": {"content": "x"}})[0] == "max_tokens"
    assert from_openai_choice({"finish_reason": "content_filter", "message": {}})[0] == "refusal"


async def test_provider_posts_request_reports_usage_and_retries_rate_limits():
    seen: list[dict] = []
    waits: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append({"auth": request.headers.get("authorization"), "body": json.loads(request.content)})
        if len(seen) == 1:
            return httpx.Response(429, headers={"retry-after": "3"})
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "tool_calls",
                        "message": {"tool_calls": [{"id": "c9", "function": {"name": "get_x", "arguments": "{}"}}]},
                    }
                ],
                "usage": {"prompt_tokens": 900, "completion_tokens": 40},
            },
        )

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)

    provider = OpenAICompatibleProvider(
        "https://api.example/v1/", "sk-test", "nemo", 512, transport=httpx.MockTransport(handler), sleep=fake_sleep
    )
    response = await provider.converse(system="s", messages=HISTORY[:1], tool_config=TOOL_CONFIG)

    assert waits == [3.0]
    assert seen[1]["auth"] == "Bearer sk-test"
    assert seen[1]["body"]["model"] == "nemo" and seen[1]["body"]["temperature"] == 0
    assert response.stop_reason == "tool_use"
    assert (response.usage.input_tokens, response.usage.output_tokens) == (900, 40)
    assert "sk-test" not in repr(provider)


async def test_provider_gives_up_after_max_retries():
    async def no_sleep(_):
        return None

    provider = OpenAICompatibleProvider(
        "http://x/v1", "", "m", 64, transport=httpx.MockTransport(lambda r: httpx.Response(503)), sleep=no_sleep
    )
    with pytest.raises(httpx.HTTPStatusError):
        await provider.converse(system="s", messages=HISTORY[:1], tool_config=TOOL_CONFIG)


def test_settings_require_a_model_and_hide_the_key(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    with pytest.raises(ValueError, match="OPENAI_MODEL"):
        Settings.from_env()

    monkeypatch.setenv("OPENAI_MODEL", "nvidia/some-model")
    monkeypatch.setenv("OPENAI_API_KEY", "nvapi-secret")
    settings = Settings.from_env()
    assert "nvapi-secret" not in repr(settings)
    assert isinstance(build_provider(settings), OpenAICompatibleProvider)
