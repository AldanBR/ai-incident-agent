"""Prometheus metrics: the agent is a production service and gets observed like one."""

from prometheus_client import Counter, Histogram

ALERTS_RECEIVED = Counter("incident_agent_alerts_received_total", "Alerts received", ["status"])
INVESTIGATIONS = Counter(
    "incident_agent_investigations_total",
    "Investigations by outcome (diagnosed, inconclusive, stale, duplicate, error)",
    ["outcome"],
)
TOOL_CALLS = Counter("incident_agent_tool_calls_total", "Tool calls made by the agent", ["tool", "status"])
GUARDRAIL_TRIGGERS = Counter(
    "incident_agent_guardrail_triggers_total",
    "Diagnoses changed by a code-level guardrail",
    ["guardrail"],
)
LLM_TOKENS = Counter(
    "incident_agent_llm_tokens_total",
    "LLM tokens consumed, by direction (input|output)",
    ["provider", "direction"],
)

LLM_LATENCY = Histogram(
    "incident_agent_llm_request_duration_seconds",
    "Latency of one LLM turn",
    ["provider"],
    buckets=(0.05, 0.25, 1, 2.5, 5, 10, 20, 40, 80),
)
LLM_STEPS = Histogram("incident_agent_llm_steps", "LLM turns per investigation", buckets=(1, 2, 3, 4, 5, 6, 8, 10, 15))
INVESTIGATION_DURATION = Histogram(
    "incident_agent_investigation_duration_seconds",
    "End-to-end investigation time",
    buckets=(0.5, 1, 2.5, 5, 10, 20, 40, 80, 160),
)
