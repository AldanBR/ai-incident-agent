from incident_agent import guardrails
from incident_agent.investigator import investigate
from incident_agent.models import Diagnosis
from incident_agent.notifier import build_discord_payload, format_console
from incident_agent.tools import SUBMIT_TOOL, ToolOutcome
from tests.conftest import VALID_DIAGNOSIS, FakeTools, SequenceProvider, tool_use, turn

FAILING = {
    "get_phpfpm_saturation": lambda _: ToolOutcome("Prometheus query failed", is_error=True),
    "get_recent_changes": lambda _: ToolOutcome('{"changes": []}'),
}


def test_enforce_leaves_supported_diagnoses_alone():
    diag = Diagnosis.model_validate(VALID_DIAGNOSIS)
    assert guardrails.enforce(diag, has_symptom_evidence=True) == (diag, [])


def test_enforce_strips_runbook_and_caps_confidence_without_evidence():
    diag = Diagnosis.model_validate({**VALID_DIAGNOSIS, "needs_human": False})
    guarded, triggered = guardrails.enforce(diag, has_symptom_evidence=False)

    assert triggered == [guardrails.NO_EVIDENCE]
    assert guarded.suggested_runbook is None
    assert guarded.confidence == guardrails.NO_EVIDENCE_MAX_CONFIDENCE
    assert guarded.needs_human is True
    assert guarded.evidence[-1].source == "guardrail"
    assert diag.suggested_runbook is not None  # the original is not mutated


def test_enforce_is_silent_when_the_model_already_complied():
    diag = Diagnosis.model_validate({**VALID_DIAGNOSIS, "suggested_runbook": None, "confidence": 0.2})
    assert guardrails.enforce(diag, has_symptom_evidence=False) == (diag, [])


def test_evidence_rules():
    assert guardrails.is_symptom_evidence("get_site_latency", is_error=False)
    assert not guardrails.is_symptom_evidence("get_site_latency", is_error=True)
    assert not guardrails.is_symptom_evidence("get_recent_changes", is_error=False)


async def test_investigation_with_only_failed_tools_cannot_suggest_a_runbook(alert):
    provider = SequenceProvider(
        [
            turn(tool_use("get_phpfpm_saturation", {}), tool_use("get_recent_changes", {}, "t2")),
            turn(tool_use(SUBMIT_TOOL, VALID_DIAGNOSIS, "t3")),
        ]
    )
    result = await investigate(alert, provider, FakeTools(FAILING), max_steps=5)

    assert result.guardrails == [guardrails.NO_EVIDENCE]
    assert result.diagnosis.suggested_runbook is None
    assert "Guardrails applied: no_symptom_evidence" in format_console(result)
    fields = build_discord_payload(result)["embeds"][0]["fields"]
    assert fields[-1]["name"] == "Guardrails applied"


async def test_investigation_with_real_evidence_keeps_the_runbook(alert):
    provider = SequenceProvider(
        [turn(tool_use("get_phpfpm_saturation", {})), turn(tool_use(SUBMIT_TOOL, VALID_DIAGNOSIS, "t2"))]
    )
    result = await investigate(alert, provider, FakeTools(), max_steps=5)
    assert result.guardrails == []
    assert result.diagnosis.suggested_runbook.value == "restart_phpfpm"
