# 0007 — Change context is first-class evidence

**Status:** accepted

## Context
Most production incidents follow a change: a deploy, a config edit, a flag flip.
The fastest question an on-call engineer asks is "what changed?". Metrics and logs
show the symptom. Without a change feed, the agent can only guess the trigger, and
it guesses the same cause for every alert with the same name.

## Decision
- The MCP server exposes `get_recent_changes(minutes, component)`. It returns
  structured events (time, type, component, summary, actor), newest first.
- Locally, events are JSON lines in Loki under `{job="changes"}`. `make demo` and the
  chaos scripts write them with `record_change`, and Grafana draws them as annotations
  on the demo-app dashboard. In AWS (phase 2) the same tool reads CloudTrail and
  ECS/EKS deployment events. The tool's contract does not change.
- The system prompt tells the model to check changes early. A change shortly before
  `startsAt` is a lead to confirm with metrics or logs, not proof. Unrelated changes
  are noise and must not be blamed.
- The scripted baseline treats a change as a lead only if it touched a component that
  can explain the alert, landed in the 15 minutes before `startsAt`, and a symptom tool
  (metrics or logs) also answered. That is a deliberately narrow rule, so evals show
  where a real model has to do better.
- Change text is untrusted: commit messages and CI strings reach the model. The MCP
  server makes summaries single-line and caps them at 200 characters, the component
  filter is validated before it becomes a LogQL selector, and an eval case hides an
  instruction in a change summary.

## Consequences
- Diagnoses can name the trigger ("started after a config change to nginx at 09:59")
  and suggest rolling back first.
- The risk is a false lead: blaming the most recent change because it is there. Evals
  cover this with distractor cases (see [0008](0008-offline-evals-by-replaying-mcp.md)).
- The change feed is only as good as its producers. Changes that bypass the pipeline
  are invisible, which is a reason to source them from the platform (CloudTrail) rather
  than from CI alone.
