# 0004 — Structured diagnosis via a `submit_diagnosis` tool

**Status:** accepted

## Context
Free-text answers are hard to route, render or evaluate, and "reply in JSON" is
unreliable across providers (especially small local models).

## Decision
The loop exposes one extra tool, `submit_diagnosis`, whose input schema is the
`Diagnosis` Pydantic model (summary, probable cause, confidence, severity, evidence,
actions, suggested runbook from an enum allowlist, `needs_human`). The loop ends only
when a submission validates. Validation errors go back to the model as a tool error
listing the bad fields, so it can fix them. After `MAX_STEPS` the agent posts an
explicit *inconclusive* diagnosis instead of guessing.

## Consequences
- Works the same with every provider that supports tool calling, without forced `tool_choice`.
- The schema is the contract for Discord rendering, metrics and future evals.
- The model can never propose a runbook outside the allowlist: it fails validation.
