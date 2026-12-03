# 0005 — Deterministic automation first; AI for the ambiguous; allowlisted remediation

**Status:** accepted (remediation execution deferred to phase 3)

## Context
Many incidents have a known signature and a known fix. An LLM adds latency, cost and
non-determinism, and should not be the thing that restarts production by itself.

## Decision
- Known problems with a clear signal → deterministic automation (alert → runbook), no model.
- Ambiguous problems → the agent investigates and **suggests** one runbook from a fixed
  allowlist (`restart_phpfpm`, `restart_nginx`, `reload_nginx_last_good_config`, `cleanup_tmp_files`).
- Execution (phase 3) goes through SSM Run Command documents that wrap Bash scripts, with
  per-runbook cooldowns and locks (DynamoDB), dry-run by default, revalidation (fail closed)
  and a human approval button in Discord for anything not explicitly auto-approved.

## Consequences
The MVP is read-only end to end. The blast radius of a bad model answer is a wrong
message in a channel, not an outage.
