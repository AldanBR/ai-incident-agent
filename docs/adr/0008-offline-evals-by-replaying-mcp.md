# 0008 — Offline evals by replaying recorded MCP outputs

**Status:** accepted

## Context
A prompt tweak, a model upgrade or a new tool can make the agent better or worse,
and a demo that worked once proves neither. Evals against the live stack are slow,
flaky and need chaos to be injected for each case. LLM-as-judge on free text is
expensive and noisy as a first gate.

## Decision
- An eval case is an alert, the tool outputs recorded during that incident, and an
  objective expectation: runbook, keywords the cause must or must not mention, tools
  that must be called, confidence band and step budget.
- `ReplayTools` implements the same `ToolExecutor` interface as the MCP client. It
  answers from the recordings: exact arguments first, then the same tool, then an
  error. The real loop, prompt and provider run unchanged.
- The model sees the real tool schemas from `evals/tool_specs.json`. An mcp-server
  test fails when that snapshot is stale.
- `incident-agent-eval record` turns a live incident into a new case, so the suite
  grows from real failures.
- CI runs the scripted baseline on every push. Every case must pass except known
  failures listed with `--allow-fail`, which stay visible in the report. Real-model
  runs are a manual workflow (`evals-llm.yml`) because they cost tokens. `--repeat`
  measures consistency, since models are not deterministic.

## Consequences
- Prompt and model changes become measurable: pass rate, steps and tokens per case.
- The checks grade decisions, not prose. A diagnosis can pass with weak wording.
  An LLM-as-judge rubric for evidence quality is a later addition, on top of this gate.
- Recordings freeze the evidence. A model that would ask a smarter question than
  the recorder did gets "no recording" for it. Cases must be re-recorded when tools change.
- The scripted baseline fails the case that needs reasoning (`5xx-after-bad-app-deploy`)
  on purpose: the suite must be able to tell a rule engine from a model.
