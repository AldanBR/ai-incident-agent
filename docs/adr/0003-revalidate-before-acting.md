# 0003 — Revalidate before acting

**Status:** accepted

## Context
Webhooks arrive late, get retried, or describe alerts that already resolved or were
silenced. Spending tokens on a resolved alert is waste; *remediating* one is dangerous.

## Decision
Before calling the model, the agent asks Alertmanager (`/api/v2/alerts?active=true&silenced=false&inhibited=false`)
whether the alert's fingerprint is still active, and drops it (`outcome=stale`) otherwise.
It also deduplicates on `fingerprint + startsAt`.

- **Investigation fails open**: if Alertmanager is unreachable, investigate anyway —
  a missed diagnosis costs more than a redundant one.
- **Remediation will fail closed** (phase 3): no confirmed firing state, no action.

## Consequences
One cheap HTTP call per alert. In AWS, dedupe moves to a DynamoDB conditional write so it
survives Lambda cold starts and concurrent deliveries.
