from incident_agent.investigator import investigate
from incident_agent.tools import SUBMIT_TOOL, ToolOutcome
from tests.conftest import VALID_DIAGNOSIS, FakeTools, SequenceProvider, tool_use, turn


async def test_happy_path_calls_tool_then_submits(alert):
    provider = SequenceProvider(
        [turn(tool_use("get_phpfpm_saturation", {})), turn(tool_use(SUBMIT_TOOL, VALID_DIAGNOSIS, "t2"))]
    )
    tools = FakeTools()
    result = await investigate(alert, provider, tools, max_steps=5)

    assert not result.inconclusive
    assert result.steps == 2
    assert result.tool_calls == ["get_phpfpm_saturation"]
    assert tools.calls == [("get_phpfpm_saturation", {})]
    # The tool result went back as a Converse toolResult block in one user turn.
    tool_turn = provider.calls[1][-1]
    assert tool_turn["role"] == "user"
    assert tool_turn["content"][0]["toolResult"]["status"] == "success"


async def test_tool_config_includes_mcp_tools_and_submit(alert):
    provider = SequenceProvider([turn(tool_use(SUBMIT_TOOL, VALID_DIAGNOSIS))])
    await investigate(alert, provider, FakeTools(), max_steps=2)
    names = [t["toolSpec"]["name"] for t in provider.tool_configs[0]["tools"]]
    assert names == ["get_phpfpm_saturation", SUBMIT_TOOL]


async def test_invalid_diagnosis_is_returned_as_error_and_retried(alert):
    bad = {**VALID_DIAGNOSIS, "confidence": 7, "suggested_runbook": "rm -rf /"}
    provider = SequenceProvider([turn(tool_use(SUBMIT_TOOL, bad)), turn(tool_use(SUBMIT_TOOL, VALID_DIAGNOSIS, "t2"))])
    result = await investigate(alert, provider, FakeTools(), max_steps=5)

    feedback = provider.calls[1][-1]["content"][0]["toolResult"]
    assert feedback["status"] == "error"
    assert "confidence" in feedback["content"][0]["text"]
    assert "suggested_runbook" in feedback["content"][0]["text"]
    # Accepted on retry, but no tool was called: the evidence guardrail caps it.
    assert result.diagnosis.summary == VALID_DIAGNOSIS["summary"]
    assert result.guardrails == ["no_symptom_evidence"]
    assert result.diagnosis.confidence == 0.3


async def test_max_steps_yields_inconclusive_diagnosis(alert):
    provider = SequenceProvider([turn(tool_use("get_phpfpm_saturation", {}, f"t{i}")) for i in range(10)])
    result = await investigate(alert, provider, FakeTools(), max_steps=3)

    assert result.inconclusive
    assert result.steps == 3
    assert result.diagnosis.needs_human
    assert result.diagnosis.confidence == 0
    assert "MAX_STEPS=3" in result.diagnosis.summary


async def test_unknown_tool_and_failing_tool_become_error_results(alert):
    def boom(_):
        raise RuntimeError("prometheus exploded")

    tools = FakeTools({"get_phpfpm_saturation": boom})
    provider = SequenceProvider(
        [
            turn(tool_use("delete_database", {}, "a"), tool_use("get_phpfpm_saturation", {}, "b")),
            turn(tool_use(SUBMIT_TOOL, VALID_DIAGNOSIS, "c")),
        ]
    )
    result = await investigate(alert, provider, tools, max_steps=3)

    results = [b["toolResult"] for b in provider.calls[1][-1]["content"]]
    assert [r["status"] for r in results] == ["error", "error"]
    assert "Unknown tool" in results[0]["content"][0]["text"]
    assert "prometheus exploded" in results[1]["content"][0]["text"]
    assert not result.inconclusive


async def test_plain_text_answer_gets_nudged(alert):
    provider = SequenceProvider(
        [turn({"text": "It is PHP."}, stop="end_turn"), turn(tool_use(SUBMIT_TOOL, VALID_DIAGNOSIS))]
    )
    result = await investigate(alert, provider, FakeTools(), max_steps=3)
    assert "submit_diagnosis" in provider.calls[1][-1]["content"][0]["text"]
    assert result.steps == 2


async def test_refusal_stops_with_inconclusive(alert):
    provider = SequenceProvider([turn({"text": ""}, stop="refusal")])
    result = await investigate(alert, provider, FakeTools(), max_steps=5)
    assert result.inconclusive
    assert "declined" in result.diagnosis.summary


async def test_tool_outcome_error_flag_is_propagated(alert):
    tools = FakeTools({"get_phpfpm_saturation": lambda a: ToolOutcome("no metrics", is_error=True)})
    provider = SequenceProvider(
        [turn(tool_use("get_phpfpm_saturation", {})), turn(tool_use(SUBMIT_TOOL, VALID_DIAGNOSIS, "t2"))]
    )
    await investigate(alert, provider, tools, max_steps=3)
    assert provider.calls[1][-1]["content"][0]["toolResult"]["status"] == "error"


async def test_truncated_turn_stops_with_inconclusive(alert):
    provider = SequenceProvider([turn(tool_use("get_phpfpm_saturation", {}), stop="max_tokens")])
    tools = FakeTools()
    result = await investigate(alert, provider, tools, max_steps=5)
    assert result.inconclusive
    assert "max_tokens" in result.diagnosis.summary
    assert tools.calls == []


async def test_token_usage_is_summed_across_turns(alert):
    from dataclasses import replace

    from incident_agent.llm.base import Usage

    turns = [turn(tool_use("get_phpfpm_saturation", {})), turn(tool_use(SUBMIT_TOOL, VALID_DIAGNOSIS, "t2"))]
    turns = [replace(turns[0], usage=Usage(1000, 50)), replace(turns[1], usage=Usage(1400, 300))]
    result = await investigate(alert, SequenceProvider(turns), FakeTools(), max_steps=5)
    assert (result.input_tokens, result.output_tokens) == (2400, 350)
