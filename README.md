# ai-incident-agent

[![CI](https://github.com/AldanBR/ai-incident-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/AldanBR/ai-incident-agent/actions/workflows/ci.yml)
![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)

An observability stack with an AI agent that **triages incidents**. Alertmanager
fires, the agent checks the alert is still real, investigates through a
**read-only MCP server** (Prometheus + Loki), and posts a **structured, validated
diagnosis** to Discord, or prints it to the console if no webhook is set.

It runs locally with one command, **with no cloud account and no API key**. The
LLM layer is pluggable: Amazon Bedrock (Converse API), the Anthropic API, a local
model through Ollama, or a deterministic offline `scripted` provider for demos and CI.

```bash
make demo          # start everything, break Nginx, wait for the agent's diagnosis
```

Example console output (scripted provider):

```text
========================================================================
DIAGNOSIS  High5xxRate  [critical]  fingerprint=4c1f0e9b2a7d3c51
provider=scripted steps=2 tools=get_site_latency,get_recent_errors,get_recent_errors
------------------------------------------------------------------------
Summary:        High5xxRate: Nginx cannot reach the PHP-FPM upstream (connection refused).
Probable cause: Nginx cannot reach the PHP-FPM upstream (connection refused): ...
Evidence:
  - [get_site_latency] {"p95_seconds": 0.004, "error_ratio_5xx": 0.97, ...}
  - [get_recent_errors] connect() failed (111: Connection refused) while connecting to upstream ...
Suggested runbook: reload_nginx_last_good_config (not executed)
========================================================================
```

## Architecture

```mermaid
flowchart LR
    subgraph app["Demo app"]
        LG[loadgen] --> NG[Nginx]
        NG -->|FastCGI| PHP[PHP-FPM]
    end

    subgraph obs["Observability"]
        NGX[nginx-exporter] --> PROM[(Prometheus)]
        FPMX[php-fpm-exporter] --> PROM
        NODE[node-exporter] --> PROM
        PT[Promtail] -->|logs| LOKI[(Loki)]
        PT -->|log-derived metrics| PROM
        PROM -->|alerts| AM[Alertmanager]
        GRAF[Grafana] --- PROM
        GRAF --- LOKI
    end

    NG -. access/error logs .-> PT
    PHP -. error logs .-> PT

    subgraph ai["Incident agent"]
        RX["/alerts receiver<br/>validate + queue"] --> PIPE{"firing?<br/>duplicate?"}
        PIPE -->|revalidate| AM
        PIPE --> LOOP["tool-use loop<br/>MAX_STEPS"]
        LOOP <-->|Converse API| LLM["LLM provider<br/>bedrock | anthropic | ollama | scripted"]
        LOOP <-->|MCP client| MCP["MCP server (read-only)<br/>get_site_latency<br/>get_phpfpm_saturation<br/>get_recent_errors<br/>query_promql (bounded)"]
        LOOP --> VAL["Pydantic Diagnosis"]
        VAL --> OUT["Discord webhook<br/>or console"]
    end

    AM -->|webhook| RX
    MCP --> PROM
    MCP --> LOKI
```

**In AWS (phase 2)** the receiver is replaced by Alertmanager → SNS → SQS (+ DLQ) → Lambda.
The pipeline code is the same; [`lambda_handler.py`](agent/src/incident_agent/lambda_handler.py)
already parses SQS/SNS envelopes and returns partial batch failures.

### What happens when an alert fires

1. **Alertmanager** posts the webhook. The receiver validates it with Pydantic, queues it and
   returns `202` at once.
2. **Filter.** Resolved alerts and repeats (same `fingerprint` + `startsAt`) are dropped.
3. **Revalidate.** The agent asks Alertmanager whether the fingerprint is *still* active and
   not silenced. If not, it stops (`outcome=stale`) and no tokens are spent.
4. **Open an MCP session**, call `list_tools()`, and convert the tools to a Bedrock Converse
   `toolConfig`, plus one local tool: `submit_diagnosis`.
5. **Tool-use loop.** The model calls tools (in parallel when it asks for several). Results go
   back as `toolResult` blocks. The loop stops at the first *valid* `submit_diagnosis` or
   after `MAX_STEPS`, which yields an explicit *inconclusive* diagnosis.
6. **Validate and deliver.** The `Diagnosis` model rejects bad fields, including runbooks
   outside the allowlist, with errors the model can fix. Delivery goes to a Discord embed
   (mentions disabled) or to the console.

The agent is itself observable: `incident_agent_*` metrics (outcomes, tool calls, LLM
latency, steps) on `/metrics`, with a provisioned Grafana dashboard.

## Quickstart

**Requirements:** Docker with Compose v2, `make`, `bash`, `curl`. On Windows, use WSL2.

```bash
git clone https://github.com/AldanBR/ai-incident-agent.git
cd ai-incident-agent
make demo                      # SCENARIO=nginx by default
make demo SCENARIO=phpfpm      # saturate PHP-FPM  -> PhpFpmSaturated
make demo SCENARIO=disk        # fill a data volume -> DiskAlmostFull
make down                      # or: make clean  (also deletes volumes)
```

| UI | URL |
|---|---|
| Grafana (anonymous viewer; admin/`GRAFANA_ADMIN_PASSWORD`) | http://127.0.0.1:3000 |
| Prometheus | http://127.0.0.1:9090 |
| Alertmanager | http://127.0.0.1:9093 |
| Demo app | http://127.0.0.1:8080 |
| MCP server (try it with the MCP Inspector) | http://127.0.0.1:8000/mcp |
| Agent health and metrics | http://127.0.0.1:8088/healthz, `/metrics` |

Every port binds to `127.0.0.1` only.

### Use a real model

Edit `.env` (created from [`.env.example`](.env.example) on first run), then run `docker compose up -d agent`.

| `LLM_PROVIDER` | What you need |
|---|---|
| `scripted` (default) | Nothing. Deterministic playbooks drive the same loop, the same MCP tools and the same validation. Not AI: it exists so the demo and CI need no credentials. |
| `anthropic` | `ANTHROPIC_API_KEY`. `ANTHROPIC_MODEL` defaults to `claude-opus-5-5`; `ANTHROPIC_EFFORT` defaults to `medium`. |
| `bedrock` | AWS credentials with access to `BEDROCK_MODEL_ID` in `AWS_REGION`. |
| `ollama` | [Ollama](https://ollama.com) on your host and `ollama pull qwen2.5:7b-instruct` (or set `OLLAMA_MODEL`). |

Set `DISCORD_WEBHOOK_URL` to post diagnoses to a channel.

### Break things by hand

```bash
make up
./chaos/break_nginx.sh        # valid config, wrong upstream port -> 502s   (undo: --restore)
./chaos/saturate_phpfpm.sh    # 16 slow clients vs 4 workers               (DURATION=150)
./chaos/fill_disk.sh          # fills a 200 MiB tmpfs, never your disk     (undo: --clean)
make logs
```

## Design decisions

Short ADRs live in [`docs/adr/`](docs/adr/README.md):

1. [The MCP server is the agent's only read path](docs/adr/0001-mcp-as-the-agents-only-read-path.md): curated tools first, plus a bounded PromQL escape hatch.
2. [Bedrock Converse is the internal format; providers are pluggable](docs/adr/0002-converse-as-internal-format-pluggable-llm.md).
3. [Revalidate before acting](docs/adr/0003-revalidate-before-acting.md): investigation fails open, remediation fails closed.
4. [Structured output comes from a `submit_diagnosis` tool validated with Pydantic](docs/adr/0004-structured-output-via-submit-tool.md).
5. [Deterministic automation comes first, AI handles the ambiguous cases, and remediation is allowlisted](docs/adr/0005-deterministic-first-ai-for-ambiguity.md).
6. [A local webhook and queue mirror SNS → SQS → Lambda](docs/adr/0006-local-webhook-mirrors-sns-sqs-lambda.md).

### Guardrails in the MVP

- **Read-only.** The agent can observe but cannot change anything. Runbooks are *suggested* from an enum allowlist and never executed.
- **Bounded queries.** Lookback is limited to 60 minutes, query length and series count are capped, and every query has a hard timeout. Violations are reported to the model and never reach Prometheus.
- **Logs are treated as untrusted.** The system prompt tells the model to ignore instructions found in tool output. Discord mentions are disabled, so model text cannot ping `@everyone`.
- **Bounded loop.** `MAX_STEPS` caps model turns. Tool output is truncated. Payload size and queue length are capped.
- **No secrets in the repo.** Configuration comes from `.env` (git-ignored), and the webhook URL is never logged.

## Repository layout

```text
agent/            Python agent (pipeline, tool loop, providers, Discord) + tests
mcp-server/       Read-only MCP server (Prometheus/Loki tools) + tests
demo-app/         Nginx + PHP-FPM demo service and traffic generator
observability/    Prometheus rules, Alertmanager, Loki, Promtail, Grafana provisioning
chaos/            Failure injection scripts
scripts/demo.sh   The `make demo` flow
infra/            Terraform / Ansible (phase 2 skeletons)
docs/             ADRs and roadmap
```

## Development

```bash
make dev           # .venv with both packages and dev tools
make test          # unit tests: LLM and MCP are mocked, no network
make lint          # ruff, shellcheck, terraform fmt, compose config
```

CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs lint (ruff, shellcheck,
`terraform fmt`/`validate`, promtool, amtool), the unit tests of both packages, and an
end-to-end `make demo` on a GitHub runner with the `scripted` provider.

## Roadmap

See [`docs/roadmap.md`](docs/roadmap.md). Planned phases:

- **Phase 2, AWS:** Terraform for EC2, SNS → SQS → Lambda with a DLQ, DynamoDB state and idempotency, Secrets Manager and least-privilege IAM. Ansible provisions the hosts and distributes the remediation scripts.
- **Phase 3, safe remediation:** SSM Run Command with an allowlist, locks, cooldowns and dry-run, plus Discord approval buttons and replies in the alert's thread.
- **Phase 4, agent quality:** OpenTelemetry/Langfuse tracing, and evals that replay recorded incidents.

## License

[MIT](LICENSE)
