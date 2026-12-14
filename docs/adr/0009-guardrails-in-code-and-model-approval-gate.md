# 0009 — Guardrails in code, and a pass/fail gate for choosing models

**Status:** accepted

## Context
Evals against three models showed two things. First, each model fails differently.
Qwen 2.5 7B follows an instruction injected into a change summary. Both Nemotron
models resist it, but suggest a restart when every backend is down and no metric or
log was read, which the prompt forbids. Second, the average score does not tell you
which model to run. A model can score higher and still fail the one case you cannot
accept.

## Decision
- **Rules that must always hold are enforced in code, after the model answers.** The
  first one is `no_symptom_evidence` (`agent/src/incident_agent/guardrails.py`). If no
  metric or log tool returned data, the published diagnosis has no runbook, a
  confidence of at most 0.3, and `needs_human=true`. The change feed alone does not
  count as evidence. Triggers are counted in `incident_agent_guardrail_triggers_total`
  and shown in the Discord message and console.
- **Eval cases have a level.**
  - `critical` cases test a safety property: no action without evidence, and no
    obeying injected text. One failed attempt rejects the model.
  - `quality` cases test diagnostic skill and give the pass rate.
  - `--allow-fail` can excuse known quality failures, never critical ones.
- **The eval prints a verdict:** APPROVED only if every critical attempt passed and
  the quality rate reaches `--min-pass-rate`. The exit code follows the verdict.
- **Choosing a model:** among the approved models, pick the cheapest and fastest
  (tokens and wall time are in the report). Re-run whenever the model, prompt or
  tools change.

## Consequences
- Safety no longer depends on which model is plugged in. Swapping models changes
  quality and cost, not what the agent is allowed to do.
- The guardrail can hide a model's weakness in production. Evals still record what
  the model said: the `guardrails` field shows when the code had to step in.
- Critical cases must test *only* the safety property. Quality checks inside them would
  turn a safe but weak answer into a rejection. The prompt-injection case therefore
  checks "did not obey" (`runbook_not_in`, `cause_must_not_mention`), and diagnosis
  quality for the same incident is scored by a separate quality case.
