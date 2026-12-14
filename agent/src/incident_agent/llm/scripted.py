"""Deterministic, offline stand-in for an LLM.

It drives the *same* loop as the real providers (tool calls through MCP,
then submit_diagnosis validated by Pydantic), using hand-written playbooks.
It exists so `make demo` and CI work with zero credentials. It is not
"the AI": swap LLM_PROVIDER to anthropic, bedrock or ollama for that.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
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
# Every playbook starts by asking what changed: most incidents follow a change.
CHANGES_STEP = ("get_recent_changes", {"minutes": 60})
# Which components' changes can plausibly explain an alert (a deliberately narrow rule).
CHANGE_SUSPECTS: dict[str, set[str]] = {"High5xxRate": {"nginx"}}
# A change counts as a lead only if it landed shortly before the alert started.
CHANGE_LEAD_WINDOW = timedelta(minutes=15)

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


def _alert_details(messages: list[dict[str, Any]]) -> dict[str, Any]:
    for line in text_of(messages[0]).splitlines():
        if line.startswith(ALERT_MARKER):
            return json.loads(line[len(ALERT_MARKER) :])
    return {}


def _alertname(messages: list[dict[str, Any]]) -> str:
    return _alert_details(messages).get("alertname", "")


def _parse_time(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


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


def _tool_json(messages: list[dict[str, Any]], tool: str) -> dict[str, Any] | None:
    """Parsed JSON of the first successful result of `tool` in the latest tool turn."""
    ids = {
        b["toolUse"]["toolUseId"]
        for m in messages
        if m["role"] == "assistant"
        for b in m["content"]
        if "toolUse" in b and b["toolUse"]["name"] == tool
    }
    for block in messages[-1]["content"]:
        result = block.get("toolResult")
        if result and result["toolUseId"] in ids and result.get("status") != "error":
            try:
                return json.loads(" ".join(c.get("text", "") for c in result["content"]))
            except ValueError:
                return None
    return None


def _change_lead(messages: list[dict[str, Any]], alertname: str) -> dict[str, Any] | None:
    """The most recent change to a component that could explain this alert, if any."""
    data = _tool_json(messages, "get_recent_changes") or {}
    suspects = CHANGE_SUSPECTS.get(alertname, set())
    started = _parse_time(_alert_details(messages).get("starts_at"))
    if started is None:
        return None
    for change in data.get("changes", []):
        when = _parse_time(change.get("time"))
        recent = when is not None and started - CHANGE_LEAD_WINDOW <= when <= started
        if recent and change.get("component") in suspects and change.get("type") in {"config_change", "deploy"}:
            return change
    return None


class ScriptedProvider:
    name = "scripted"

    async def converse(
        self, *, system: str, messages: list[dict[str, Any]], tool_config: dict[str, Any]
    ) -> LLMResponse:
        alertname = _alertname(messages)
        if len(messages) == 1:
            playbook = [CHANGES_STEP, *PLAYBOOKS.get(alertname, DEFAULT_PLAYBOOK)]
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
        # Evidence means a symptom tool answered; a change feed alone proves nothing.
        has_data = any(not e["finding"].startswith("error:") and e["source"] != "get_recent_changes" for e in evidence)
        confidence = (0.6 if alertname in CONCLUSIONS else 0.2) if has_data else 0.1
        summary = f"{alertname}: {cause.split(':')[0]}."
        lead = _change_lead(messages, alertname) if has_data else None
        if lead:
            cause = f"Triggered by a recent {lead['type']} at {lead['time']}: {lead.get('summary', '?')}. {cause}"
            summary = f"{alertname}: started after a {lead['type']} to {lead['component']} at {lead['time']}."
            actions = ["Roll back the recent change first; it is the most likely trigger.", *actions][:5]
            confidence = 0.8
        if not has_data:
            # No evidence, no runbook: never suggest an action the data does not support.
            runbook = None
            summary = f"{alertname}: observability tools returned no data; conclusion is a guess from the alert alone."
        diagnosis = {
            "summary": summary[:400],
            "probable_cause": cause[:600],
            "confidence": confidence,
            "severity": severity,
            "evidence": evidence,
            "recommended_actions": actions,
            "suggested_runbook": runbook,
            "needs_human": True,
        }
        content = [{"toolUse": {"toolUseId": "scripted-submit", "name": SUBMIT_TOOL, "input": diagnosis}}]
        return LLMResponse("tool_use", {"role": "assistant", "content": content})
