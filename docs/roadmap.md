# Roadmap

## Phase 1 — Local MVP ✅
- [x] Compose stack: Prometheus, Alertmanager, Grafana (provisioned dashboards), Loki + Promtail
- [x] Demo app (Nginx + PHP-FPM) with exporters and a traffic generator
- [x] Read-only MCP server: curated tools + bounded PromQL
- [x] Agent: revalidation, dedupe, MCP client → Converse `toolConfig`, tool-use loop with `MAX_STEPS`
- [x] Pydantic-validated diagnosis → Discord webhook (or console)
- [x] Pluggable LLM: Bedrock, Anthropic API, Ollama, scripted
- [x] Chaos scripts + `make demo`
- [x] CI: ruff, shellcheck, terraform fmt/validate, promtool/amtool, unit tests
- [x] CI: end-to-end `make demo` job green on GitHub Actions

## Phase 2 — AWS with Terraform and Ansible
- [ ] EC2 for the observability stack (private subnet, SSM Session Manager, no SSH)
- [ ] Alertmanager → SNS → SQS (+ DLQ and redrive alarm) → Lambda (container image)
- [ ] DynamoDB for idempotency (conditional writes) and remediation cooldowns
- [ ] Secrets Manager for the Discord webhook and API keys
- [ ] Least-privilege IAM (Bedrock model-scoped, SQS queue-scoped, SSM document-scoped)
- [ ] Ansible: provision the observability host; distribute remediation scripts
- [ ] Migrate Promtail → Grafana Alloy (Promtail reached end of life in 2026)

## Phase 3 — Safe remediation
- [ ] SSM Run Command documents wrapping allowlisted Bash scripts
- [ ] Locks + per-runbook cooldowns, dry-run by default
- [ ] Revalidate (fail closed) immediately before executing
- [ ] Discord bot: reply in the alert's thread, Approve/Reject buttons, audit log
- [ ] Deterministic runbooks for known signatures (no model in the loop)

## Phase 4 — Agent quality
- [ ] Tracing of every investigation (OpenTelemetry → Tempo, or Langfuse)
- [ ] Evals: replay recorded incidents (tool outputs + expected cause) against providers/prompts
- [ ] Cost and latency budgets per investigation, tracked in Grafana
