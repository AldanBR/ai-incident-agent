import json
from types import SimpleNamespace

import httpx
import pytest

from incident_agent.config import Settings
from incident_agent.llm import build_provider
from incident_agent.llm.anthropic_api import AnthropicProvider, to_anthropic_messages, to_anthropic_tools
from incident_agent.llm.base import public
from incident_agent.llm.bedrock import BedrockProvider
from incident_agent.llm.ollama import OllamaProvider, from_ollama_message, to_ollama_messages
from incident_agent.llm.scripted import ScriptedProvider

TOOL_CONFIG = {
    "tools": [{"toolSpec": {"name": "get_x", "description": "X", "inputSchema": {"json": {"type": "object"}}}}]
}
HISTORY = [
    {"role": "user", "content": [{"text": "alert"}]},
    {
        "role": "assistant",
        "content": [{"text": "checking"}, {"toolUse": {"toolUseId": "u1", "name": "get_x", "input": {"a": 1}}}],
    },
    {"role": "user", "content": [{"toolResult": {"toolUseId": "u1", "content": [{"text": "42"}], "status": "error"}}]},
]


# --- Anthropic -----------------------------------------------------------------


def test_anthropic_tool_and_message_translation():
    assert to_anthropic_tools(TOOL_CONFIG) == [
        {"name": "get_x", "description": "X", "input_schema": {"type": "object"}}
    ]
    msgs = to_anthropic_messages(HISTORY)
    assert msgs[1]["content"][1] == {"type": "tool_use", "id": "u1", "name": "get_x", "input": {"a": 1}}
    assert msgs[2]["content"][0] == {"type": "tool_result", "tool_use_id": "u1", "content": "42", "is_error": True}


def test_anthropic_replays_native_blocks_verbatim():
    native = [{"type": "thinking", "thinking": "", "signature": "sig"}, {"type": "text", "text": "hi"}]
    msgs = to_anthropic_messages([{"role": "assistant", "content": [{"text": "hi"}], "_native": native}])
    assert msgs[0]["content"] == native


class FakeAnthropicMessages:
    def __init__(self):
        self.kwargs = None

    async def create(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(
            stop_reason="tool_use",
            content=[
                SimpleNamespace(type="thinking", thinking=""),
                SimpleNamespace(type="text", text="Looking at PHP-FPM."),
                SimpleNamespace(type="tool_use", id="tu_1", name="get_x", input={"a": 2}),
            ],
            usage=SimpleNamespace(input_tokens=1200, output_tokens=85),
        )


async def test_anthropic_provider_request_and_response():
    messages = FakeAnthropicMessages()
    client = SimpleNamespace(beta=SimpleNamespace(messages=messages))
    provider = AnthropicProvider("claude-opus-5-5", "medium", 1024, client=client)
    response = await provider.converse(system="sys", messages=HISTORY[:1], tool_config=TOOL_CONFIG)

    assert messages.kwargs["model"] == "claude-opus-5-5"
    assert messages.kwargs["output_config"] == {"effort": "medium"}
    assert messages.kwargs["fallbacks"] == "default"
    assert response.stop_reason == "tool_use"
    assert response.message["content"] == [
        {"text": "Looking at PHP-FPM."},
        {"toolUse": {"toolUseId": "tu_1", "name": "get_x", "input": {"a": 2}}},
    ]
    assert len(response.message["_native"]) == 3  # thinking block kept for replay
    assert (response.usage.input_tokens, response.usage.output_tokens) == (1200, 85)


# --- Bedrock -------------------------------------------------------------------


class FakeBedrock:
    def __init__(self):
        self.kwargs = None

    def converse(self, **kwargs):
        self.kwargs = kwargs
        return {
            "stopReason": "end_turn",
            "output": {"message": {"role": "assistant", "content": [{"text": "done"}]}},
            "usage": {"inputTokens": 300, "outputTokens": 20, "totalTokens": 320},
        }


async def test_bedrock_sends_converse_shapes_without_private_keys():
    fake = FakeBedrock()
    provider = BedrockProvider("anthropic.claude-opus-5-5", "us-east-1", 512, client=fake)
    history = [*HISTORY[:1], {"role": "assistant", "content": [{"text": "x"}], "_native": ["secret"]}]
    response = await provider.converse(system="sys", messages=history, tool_config=TOOL_CONFIG)

    assert fake.kwargs["toolConfig"] is TOOL_CONFIG
    assert fake.kwargs["system"] == [{"text": "sys"}]
    assert all("_native" not in m for m in fake.kwargs["messages"])
    assert response.stop_reason == "end_turn"
    assert (response.usage.input_tokens, response.usage.output_tokens) == (300, 20)


# --- Ollama --------------------------------------------------------------------


def test_ollama_message_translation():
    out = to_ollama_messages("sys", HISTORY)
    assert out[0] == {"role": "system", "content": "sys"}
    assert out[2]["tool_calls"] == [{"function": {"name": "get_x", "arguments": {"a": 1}}}]
    assert out[3] == {"role": "tool", "tool_name": "get_x", "content": "42"}


def test_ollama_parses_string_arguments():
    stop, msg = from_ollama_message(
        {"content": "", "tool_calls": [{"function": {"name": "get_x", "arguments": '{"a": 3}'}}]}
    )
    assert stop == "tool_use"
    assert msg["content"][0]["toolUse"]["input"] == {"a": 3}
    stop, msg = from_ollama_message({"content": "bye"})
    assert stop == "end_turn"


async def test_ollama_provider_posts_chat_request():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "message": {"content": "", "tool_calls": [{"function": {"name": "get_x", "arguments": {}}}]},
                "prompt_eval_count": 50,
                "eval_count": 7,
            },
        )

    provider = OllamaProvider("http://ollama", "qwen", transport=httpx.MockTransport(handler))
    response = await provider.converse(system="s", messages=HISTORY[:1], tool_config=TOOL_CONFIG)
    assert seen["model"] == "qwen" and seen["stream"] is False
    assert seen["options"]["num_ctx"] == 8192
    assert seen["tools"][0]["function"]["name"] == "get_x"
    assert response.stop_reason == "tool_use"
    assert (response.usage.input_tokens, response.usage.output_tokens) == (50, 7)


# --- Factory -------------------------------------------------------------------


@pytest.mark.parametrize(("provider", "cls"), [("scripted", ScriptedProvider), ("ollama", OllamaProvider)])
def test_build_provider(provider, cls):
    assert isinstance(build_provider(Settings(llm_provider=provider)), cls)


def test_build_provider_rejects_unknown():
    with pytest.raises(ValueError):
        build_provider(Settings(llm_provider="gpt"))


def test_public_strips_private_keys():
    assert public({"role": "user", "content": [], "_native": 1}) == {"role": "user", "content": []}
