"""The tool-use loop: model asks for tools, MCP answers, until a valid diagnosis or MAX_STEPS."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

from pydantic import ValidationError

from . import guardrails
from .llm.base import LLMProvider, Usage
from .metrics import LLM_LATENCY, LLM_STEPS, LLM_TOKENS, TOOL_CALLS
from .models import Alert, Diagnosis, Evidence, InvestigationResult, Severity
from .prompts import NUDGE, SYSTEM_PROMPT, alert_prompt
from .tools import SUBMIT_TOOL, ToolExecutor, ToolOutcome, submit_diagnosis_spec, to_tool_config, tool_result, tool_uses

logger = logging.getLogger(__name__)

SEVERITY_FROM_LABEL = {"critical": Severity.CRITICAL, "warning": Severity.MEDIUM, "info": Severity.LOW}


def _user(*blocks: dict[str, Any]) -> dict[str, Any]:
    return {"role": "user", "content": list(blocks)}


async def _run_tool(tools: ToolExecutor, known: set[str], use: dict[str, Any]) -> ToolOutcome:
    name = use["name"]
    if name not in known:
        TOOL_CALLS.labels(tool="unknown", status="rejected").inc()
        return ToolOutcome(f"Unknown tool {name!r}. Available: {sorted(known)}", is_error=True)
    try:
        outcome = await tools.call(name, use.get("input") or {})
    except Exception as exc:  # noqa: BLE001 - any tool failure becomes data for the model
        logger.warning("tool %s failed: %s", name, exc)
        outcome = ToolOutcome(f"Tool call failed: {exc.__class__.__name__}: {exc}", is_error=True)
    TOOL_CALLS.labels(tool=name, status="error" if outcome.is_error else "ok").inc()
    return outcome


def _validate_submission(use: dict[str, Any]) -> tuple[Diagnosis | None, ToolOutcome]:
    try:
        diagnosis = Diagnosis.model_validate(use.get("input") or {})
    except ValidationError as exc:
        errors = [{"field": ".".join(map(str, e["loc"])), "error": e["msg"]} for e in exc.errors()][:10]
        return None, ToolOutcome("Diagnosis rejected, fix and resubmit: " + json.dumps(errors), is_error=True)
    return diagnosis, ToolOutcome("accepted")


def inconclusive(alert: Alert, steps: int, calls: list[str], reason: str) -> Diagnosis:
    return Diagnosis(
        summary=f"{alert.name}: automated investigation was inconclusive ({reason}).",
        probable_cause="Unknown. The agent could not reach a supported conclusion.",
        confidence=0.0,
        severity=SEVERITY_FROM_LABEL.get(alert.labels.get("severity", ""), Severity.HIGH),
        evidence=[Evidence(source="agent", finding=f"{steps} model turns; tools called: {', '.join(calls) or 'none'}")],
        recommended_actions=["Investigate manually from the alert's dashboard and runbook."],
        suggested_runbook=None,
        needs_human=True,
    )


async def investigate(alert: Alert, provider: LLMProvider, tools: ToolExecutor, max_steps: int) -> InvestigationResult:
    specs = await tools.list_tools()
    known = {s.name for s in specs}
    tool_config = to_tool_config([*specs, submit_diagnosis_spec()])
    messages: list[dict[str, Any]] = [_user({"text": alert_prompt(alert)})]
    calls: list[str] = []
    usage = Usage()
    has_evidence = False

    def result(diagnosis: Diagnosis, steps: int, inconclusive_: bool = False) -> InvestigationResult:
        LLM_STEPS.observe(steps)
        guarded, triggered = guardrails.enforce(diagnosis, has_evidence)
        return InvestigationResult(
            alert_name=alert.name,
            fingerprint=alert.fingerprint,
            diagnosis=guarded,
            guardrails=triggered,
            steps=steps,
            tool_calls=calls,
            provider=provider.name,
            inconclusive=inconclusive_,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
        )

    for step in range(1, max_steps + 1):
        started = time.perf_counter()
        response = await provider.converse(system=SYSTEM_PROMPT, messages=messages, tool_config=tool_config)
        LLM_LATENCY.labels(provider=provider.name).observe(time.perf_counter() - started)
        usage = usage + response.usage
        LLM_TOKENS.labels(provider=provider.name, direction="input").inc(response.usage.input_tokens)
        LLM_TOKENS.labels(provider=provider.name, direction="output").inc(response.usage.output_tokens)
        messages = [*messages, response.message]

        if response.stop_reason == "max_tokens":
            # A truncated turn may hold an incomplete toolUse; replaying it would fail.
            return result(inconclusive(alert, step, calls, "model output truncated (max_tokens)"), step, True)

        uses = tool_uses(response.message)
        if not uses:
            if response.stop_reason == "refusal":
                return result(inconclusive(alert, step, calls, "model declined"), step, True)
            messages = [*messages, _user({"text": NUDGE})]
            continue

        for use in uses:
            if use["name"] == SUBMIT_TOOL:
                diagnosis, _ = _validate_submission(use)
                if diagnosis is not None:
                    return result(diagnosis, step)

        async def outcome_for(use: dict[str, Any]) -> ToolOutcome:
            if use["name"] == SUBMIT_TOOL:  # an invalid submission: tell the model what to fix
                return _validate_submission(use)[1]
            return await _run_tool(tools, known, use)

        # Parallel tool calls run concurrently; all results go back in one user turn.
        outcomes = await asyncio.gather(*(outcome_for(use) for use in uses))
        calls = [*calls, *(u["name"] for u in uses if u["name"] != SUBMIT_TOOL)]
        has_evidence = has_evidence or any(
            u["name"] in known and guardrails.is_symptom_evidence(u["name"], o.is_error)
            for u, o in zip(uses, outcomes, strict=True)
        )
        messages = [*messages, _user(*(tool_result(u["toolUseId"], o) for u, o in zip(uses, outcomes, strict=True)))]

    return result(
        inconclusive(alert, max_steps, calls, f"no valid diagnosis after MAX_STEPS={max_steps}"), max_steps, True
    )
