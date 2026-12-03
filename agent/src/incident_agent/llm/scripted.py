"""Deterministic, offline stand-in for an LLM.

It drives the *same* loop as the real providers (tool calls through MCP,
then submit_diagnosis validated by Pydantic), using hand-written playbooks.
It exists so `make demo` and CI work with zero credentials. It is not
"the AI": swap LLM_PROVIDER to anthropic, bedrock or ollama for that.
"""

from __future__ import annotations

import json
from typing import Any

from ..prompts import ALERT_MARKER
from ..tools import SUBMIT_TOOL
from .base import LLMResponse, text_of

PLAYBOOKS: dict[str, list[tuple[str, dict[str, Any]]]] = {
    "PhpFpmSaturated": [
        ("get_phpfpm_saturation", {}),
        ("get_site_latency", {"window_minutes": 5}),
        ("get_recent_errors", {"source": "php", "minutes": 10, "limit": 10}),
    ],
    "HighLatencyP95": [
        ("get_site_latency", {"window_minutes": 5}),
        ("get_phpfpm_saturation", {}),
        ("get_recent_errors", {"source": "php", "minutes": 10, "limit": 10}),
    ],
    "High5xxRate": [
        ("get_site_latency", {"window_minutes": 5}),
        ("get_recent_errors", {"source": "nginx_error", "minutes": 10, "limit": 10}),
        ("get_recent_errors", {"source": "nginx_5xx", "minutes": 10, "limit": 5}),
    ],
    "NginxDown": [
        ("query_promql", {"query": "nginx_up"}),
        ("get_recent_errors", {"source": "nginx_error", "minutes": 10, "limit": 10}),
    ],
    "DiskAlmostFull": [
        (
            "query_promql",
            {
                "query": 'node_filesystem_avail_bytes{mountpoint="/demo-data"} '
                '/ node_filesystem_size_bytes{mountpoint="/demo-data"}',
                "window_minutes": 15,
            },
        ),
        ("get_recent_errors", {"source": "php", "minutes": 10, "limit": 10}),
    ],
}
DEFAULT_PLAYBOOK = [("get_site_latency", {"window_minutes": 5})]

# alertname -> (probable cause, runbook, actions, severity)
CONCLUSIONS: dict[str, tuple[str, str | None, list[str], str]] = {
    "PhpFpmSaturated": (
        "PHP-FPM worker pool is exhausted: requests are slow (slow downstream calls in the PHP log) "
        "so every worker is busy and new requests queue on the listen socket.",
        "restart_phpfpm",
        [
            "Find what made requests slow (downstream dependency) before restarting: a restart only drains the queue.",
            "If saturation persists, raise pm.max_children within the memory budget.",
        ],
        "high",
    ),
    "HighLatencyP95": (
        "Latency is driven by slow PHP requests; check PHP-FPM saturation and downstream calls.",
        None,
        ["Correlate with PHP-FPM saturation and slow-request logs.", "Check recent deploys."],
        "medium",
    ),
    "High5xxRate": (
        "Nginx cannot reach the PHP-FPM upstream (connection refused): the upstream address/port "
        "in the Nginx config is wrong or PHP-FPM is not listening.",
        "reload_nginx_last_good_config",
        [
            "Diff the live Nginx config against the last known good version.",
            "Confirm PHP-FPM is listening on the configured port.",
        ],
        "critical",
    ),
    "NginxDown": (
        "Nginx is not serving requests (exporter cannot read stub_status).",
        "restart_nginx",
        ["Check the Nginx container/process and its error log.", "Validate config with nginx -t before restart."],
        "critical",
    ),
    "DiskAlmostFull": (
        "The data volume is almost full; a large file was written recently.",
        "cleanup_tmp_files",
        ["Identify the largest recent files on the volume.", "Add retention/cleanup for that path."],
        "medium",
    ),
}


def _alertname(messages: list[dict[str, Any]]) -> str:
    for line in text_of(messages[0]).splitlines():
        if line.startswith(ALERT_MARKER):
            return json.loads(line[len(ALERT_MARKER) :]).get("alertname", "")
    return ""


def _evidence(messages: list[dict[str, Any]]) -> list[dict[str, str]]:
    names = {
        b["toolUse"]["toolUseId"]: b["toolUse"]["name"]
        for m in messages
        if m["role"] == "assistant"
        for b in m["content"]
        if "toolUse" in b
    }
    evidence = []
    for block in messages[-1]["content"]:
        result = block.get("toolResult")
        if not result:
            continue
        text = " ".join(c.get("text", "") for c in result["content"]).replace("\n", " ")
        status = "error: " if result.get("status") == "error" else ""
        evidence.append({"source": names.get(result["toolUseId"], "tool"), "finding": (status + text)[:390]})
    return evidence or [{"source": "alert", "finding": "No tool output was available."}]


class ScriptedProvider:
    name = "scripted"

    async def converse(
        self, *, system: str, messages: list[dict[str, Any]], tool_config: dict[str, Any]
    ) -> LLMResponse:
        alertname = _alertname(messages)
        if len(messages) == 1:
            playbook = PLAYBOOKS.get(alertname, DEFAULT_PLAYBOOK)
            content = [
                {"toolUse": {"toolUseId": f"scripted-{i}", "name": name, "input": args}}
                for i, (name, args) in enumerate(playbook)
            ]
            return LLMResponse("tool_use", {"role": "assistant", "content": content})

        cause, runbook, actions, severity = CONCLUSIONS.get(
            alertname,
            ("No playbook for this alert; evidence attached for a human.", None, ["Investigate manually."], "medium"),
        )
        evidence = _evidence(messages)[:8]
        has_data = any(not e["finding"].startswith("error:") for e in evidence)
        confidence = (0.6 if alertname in CONCLUSIONS else 0.2) if has_data else 0.1
        summary = f"{alertname}: {cause.split(':')[0]}."
        if not has_data:
            summary = f"{alertname}: observability tools returned no data; conclusion is a guess from the alert alone."
        diagnosis = {
            "summary": summary,
            "probable_cause": cause,
            "confidence": confidence,
            "severity": severity,
            "evidence": evidence,
            "recommended_actions": actions,
            "suggested_runbook": runbook,
            "needs_human": True,
        }
        content = [{"toolUse": {"toolUseId": "scripted-submit", "name": SUBMIT_TOOL, "input": diagnosis}}]
        return LLMResponse("tool_use", {"role": "assistant", "content": content})
