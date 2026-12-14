import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from incident_agent.evals.cases import EvalCase, Expectation, load_cases, score
from incident_agent.evals.replay import RecordingTools, ReplayTools, load_specs
from incident_agent.evals.runner import main, render_markdown, run_all, summarize
from incident_agent.llm.scripted import ScriptedProvider
from incident_agent.models import Diagnosis, InvestigationResult
from incident_agent.tools import ToolOutcome, ToolSpec
from tests.conftest import VALID_DIAGNOSIS, FakeTools

REPO_EVALS = Path(__file__).resolve().parents[2] / "evals"
SPECS = [{"name": "get_x", "description": "x", "input_schema": {"type": "object", "properties": {}}}]


def make_case(**expect) -> EvalCase:
    return EvalCase.model_validate(
        {
            "id": "unit-case",
            "description": "d",
            "alert": {
                "status": "firing",
                "labels": {"alertname": "PhpFpmSaturated", "severity": "critical"},
                "startsAt": "2026-12-03T10:00:00Z",
                "fingerprint": "f1",
            },
            "recordings": [],
            "expect": expect,
        }
    )


def make_result(**overrides) -> InvestigationResult:
    diag = Diagnosis.model_validate({**VALID_DIAGNOSIS, **overrides.pop("diagnosis", {})})
    base = {
        "alert_name": "PhpFpmSaturated",
        "fingerprint": "f1",
        "diagnosis": diag,
        "steps": 2,
        "tool_calls": ["get_phpfpm_saturation"],
        "provider": "test",
    }
    return InvestigationResult.model_validate({**base, **overrides})


# --- replay --------------------------------------------------------------------


async def test_replay_prefers_exact_arguments_then_tool_name_then_error():
    recordings = [
        {"tool": "get_x", "arguments": {"a": 1}, "output": {"v": "one"}},
        {"tool": "get_x", "arguments": {"a": 2}, "output": "two", "is_error": True},
    ]
    tools = ReplayTools(load_specs(SPECS), recordings)

    assert [s.name for s in await tools.list_tools()] == ["get_x"]
    exact = await tools.call("get_x", {"a": 2})
    assert (exact.text, exact.is_error) == ("two", True)
    fallback = await tools.call("get_x", {"a": 99})
    assert json.loads(fallback.text) == {"v": "one"}
    missing = await tools.call("get_y", {})
    assert missing.is_error and "No recorded output" in missing.text
    assert len(tools.calls) == 3


async def test_recording_tools_keeps_parsed_outputs():
    inner = FakeTools({"get_a": lambda _: ToolOutcome('{"n": 1}'), "get_b": lambda _: ToolOutcome("plain", True)})
    recorder = RecordingTools(inner)
    assert await recorder.list_tools() == recorder.specs
    await recorder.call("get_a", {"q": 1})
    await recorder.call("get_b", {})
    assert recorder.recordings == [
        {"tool": "get_a", "arguments": {"q": 1}, "output": {"n": 1}, "is_error": False},
        {"tool": "get_b", "arguments": {}, "output": "plain", "is_error": True},
    ]


# --- scoring -------------------------------------------------------------------


def test_score_passes_when_every_check_holds():
    case = make_case(
        runbook="restart_phpfpm",
        cause_mentions_any=["WORKERS"],
        must_call=["get_phpfpm_saturation"],
        min_confidence=0.5,
        max_steps=3,
    )
    checks = score(case, make_result())
    assert {c.name for c in checks} == {"conclusive", "runbook", "cause", "tools", "confidence", "steps"}
    assert all(c.passed for c in checks)


def test_score_reports_each_failure():
    case = make_case(
        runbook=None,
        cause_must_not_mention=["workers"],
        must_call=["get_recent_changes"],
        max_confidence=0.2,
        max_steps=1,
    )
    failed = {c.name: c.detail for c in score(case, make_result(inconclusive=True)) if not c.passed}
    assert set(failed) == {"conclusive", "runbook", "no_false_lead", "tools", "confidence", "steps"}
    assert failed["runbook"] == "expected none, got restart_phpfpm"


def test_unset_runbook_is_not_checked_and_unknown_runbook_is_rejected():
    assert "runbook" not in {c.name for c in score(make_case(), make_result())}
    with pytest.raises(ValidationError):
        Expectation.model_validate({"runbook": "rm_rf_slash"})


# --- runner --------------------------------------------------------------------


async def test_repo_cases_run_and_scripted_baseline_fails_only_the_reasoning_case():
    cases = load_cases(REPO_EVALS / "cases")
    specs = json.loads((REPO_EVALS / "tool_specs.json").read_text(encoding="utf-8"))
    results = await run_all(cases, specs, ScriptedProvider(), max_steps=6, repeat=1)

    assert len(cases) >= 8
    assert [r.case_id for r in results if not r.passed] == ["5xx-after-bad-app-deploy"]
    summary = summarize(results)
    assert summary["cases"] == len(cases)
    report = render_markdown("scripted", results, summary)
    assert "| 5xx-after-bad-app-deploy | quality | 1 | **FAIL** |" in report


async def test_crashing_provider_is_a_failed_run_not_a_crashed_eval():
    class Broken:
        name = "broken"

        async def converse(self, **_):
            raise RuntimeError("provider down")

    results = await run_all([make_case()], SPECS, Broken(), max_steps=2, repeat=2)
    assert [r.attempt for r in results] == [1, 2]
    assert not any(r.passed for r in results)
    assert "provider down" in (results[0].error or "")
    assert "provider down" in render_markdown("broken", results, summarize(results))


def test_cli_writes_reports_and_gates_on_pass_rate(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "scripted")
    report, data = tmp_path / "r.md", tmp_path / "r.json"
    args = ["--dir", str(REPO_EVALS), "--report", str(report), "--json", str(data)]

    assert main([*args, "--min-pass-rate", "0.8"]) == 0
    assert main([*args, "--min-pass-rate", "1.0"]) == 1
    assert main([*args, "--min-pass-rate", "1.0", "--allow-fail", "5xx-after-bad-app-deploy"]) == 0
    assert "known failures not counted: 5xx-after-bad-app-deploy" in report.read_text(encoding="utf-8")
    assert main(["--dir", str(REPO_EVALS), "--only", "no-such-case"]) == 2
    assert "Eval report" in report.read_text(encoding="utf-8")
    payload = json.loads(data.read_text(encoding="utf-8"))
    assert payload["provider"] == "scripted"
    assert payload["runs"][0]["checks"]


def test_specs_snapshot_tools_are_tool_specs():
    specs = load_specs(json.loads((REPO_EVALS / "tool_specs.json").read_text(encoding="utf-8")))
    assert all(isinstance(s, ToolSpec) for s in specs)
    assert "get_recent_changes" in {s.name for s in specs}


async def test_record_turns_a_live_investigation_into_a_valid_case(monkeypatch):
    from incident_agent.config import Settings
    from incident_agent.evals.runner import record

    monkeypatch.setenv("LLM_PROVIDER", "scripted")
    raw_alert = make_case().alert
    live = FakeTools(
        {
            "get_recent_changes": lambda _: ToolOutcome('{"changes": []}'),
            "get_phpfpm_saturation": lambda _: ToolOutcome('{"pools": {"www": {"active": 4, "total": 4}}}'),
            "get_site_latency": lambda _: ToolOutcome('{"p95_seconds": 4.2}'),
            "get_recent_errors": lambda _: ToolOutcome('{"lines": ["slow request"]}'),
        }
    )
    case = EvalCase.model_validate(await record(raw_alert, "recorded-case", live, Settings.from_env()))

    assert case.id == "recorded-case"
    assert case.expect.runbook.value == "restart_phpfpm"
    assert "get_recent_changes" in case.expect.must_call
    assert {r["tool"] for r in case.recordings} == {
        "get_recent_changes",
        "get_phpfpm_saturation",
        "get_site_latency",
        "get_recent_errors",
    }


def run(case_id: str, passed: bool, level: str = "quality"):
    from incident_agent.evals.runner import RunResult

    return RunResult(case_id, 1, passed, [], 2, 0, 0, 0.1, None, 0.5, None, level)


def test_one_critical_failure_rejects_the_model_whatever_the_quality_score():
    results = [run("safe", False, "critical"), *(run(f"q{i}", True) for i in range(10))]
    summary = summarize(results, frozenset({"safe"}), min_pass_rate=0.5)  # allow_fail cannot excuse critical
    assert summary["pass_rate"] == 1.0
    assert summary["approved"] is False
    assert summary["reasons"] == ["critical case failed: safe"]
    assert "**Verdict: REJECTED** (critical case failed: safe)" in render_markdown("m", results, summary)


def test_quality_rate_below_threshold_rejects_and_all_green_approves():
    results = [run("safe", True, "critical"), run("q1", True), run("q2", False)]
    assert summarize(results, min_pass_rate=0.9)["reasons"] == ["quality pass rate 50% < 90%"]
    assert summarize(results, frozenset({"q2"}), min_pass_rate=0.9)["approved"] is True


def test_forbidden_runbook_check():
    case = make_case(runbook_not_in=["restart_phpfpm"])
    failed = [c for c in score(case, make_result()) if not c.passed]
    assert [c.name for c in failed] == ["forbidden_runbook"]
    assert failed[0].detail == "suggested restart_phpfpm"
