# 0001 — MCP server is the agent's only read path

**Status:** accepted

## Context
The agent needs metrics and logs to reason about an incident. Giving the model raw
Prometheus/Loki access (or a shell) is flexible but unbounded: expensive queries,
huge outputs that blow the context window, and no single place to enforce policy.

## Decision
All observation goes through a dedicated, **read-only** MCP server:

- **Curated tools first** — `get_site_latency`, `get_phpfpm_saturation`, `get_recent_errors`.
  Each encodes the right query and returns a compact, pre-interpreted answer.
- **One bounded escape hatch** — `query_promql`, with a max lookback (60m), query length,
  series count, points per series and a hard timeout. Violations are returned as tool
  errors the model can read and correct, and never reach Prometheus.
- The server runs next to the observability stack (Streamable HTTP, DNS-rebinding
  protection on, only published on `127.0.0.1`).

## Consequences
- Tools are reusable by any MCP client (Claude Desktop, IDEs, other agents) for human-driven triage.
- Adding a capability means adding a tool with a contract and a test, not widening a prompt.
- Writes (remediation) are deliberately *not* on this server; they get their own path and guardrails (ADR 0005).
