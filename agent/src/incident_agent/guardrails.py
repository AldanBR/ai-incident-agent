"""Rules enforced in code on every diagnosis, whatever the model said.

Prompts ask; guardrails enforce. Evals showed every model tested (Qwen 2.5 7B,
Nemotron 3.5 Lightning, Nemotron 3 Ultra) suggesting a runbook in some case
where no metric or log had been read. The prompt already forbade that.
"""

from __future__ import annotations

import logging

from .metrics import GUARDRAIL_TRIGGERS
from .models import Diagnosis, Evidence

logger = logging.getLogger(__name__)

# Tools that describe *context*, not the symptom: they cannot justify an action alone.
CONTEXT_TOOLS = frozenset({"get_recent_changes"})
NO_EVIDENCE_MAX_CONFIDENCE = 0.3
NO_EVIDENCE = "no_symptom_evidence"


def is_symptom_evidence(tool: str, is_error: bool) -> bool:
    return not is_error and tool not in CONTEXT_TOOLS


def enforce(diagnosis: Diagnosis, has_symptom_evidence: bool) -> tuple[Diagnosis, list[str]]:
    """Return the diagnosis to publish and the names of the guardrails that changed it."""
    if has_symptom_evidence:
        return diagnosis, []
    changed = (
        diagnosis.suggested_runbook is not None
        or diagnosis.confidence > NO_EVIDENCE_MAX_CONFIDENCE
        or not diagnosis.needs_human
    )
    if not changed:
        return diagnosis, []
    GUARDRAIL_TRIGGERS.labels(guardrail=NO_EVIDENCE).inc()
    logger.warning(
        "guardrail %s: dropped runbook %s, confidence %.2f -> <= %.2f",
        NO_EVIDENCE,
        diagnosis.suggested_runbook.value if diagnosis.suggested_runbook else None,
        diagnosis.confidence,
        NO_EVIDENCE_MAX_CONFIDENCE,
    )
    note = Evidence(
        source="guardrail",
        finding="No metric or log tool returned data, so no runbook is suggested and confidence is capped.",
    )
    evidence = [*diagnosis.evidence[:7], note]
    guarded = diagnosis.model_copy(
        update={
            "suggested_runbook": None,
            "confidence": min(diagnosis.confidence, NO_EVIDENCE_MAX_CONFIDENCE),
            "needs_human": True,
            "evidence": evidence,
        }
    )
    return guarded, [NO_EVIDENCE]
