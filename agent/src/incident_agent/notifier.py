"""Deliver a diagnosis: Discord webhook if configured, console otherwise."""

from __future__ import annotations

import logging
from typing import Any, Protocol

import httpx

from .models import InvestigationResult, Severity

logger = logging.getLogger(__name__)

COLORS = {Severity.CRITICAL: 0xD32F2F, Severity.HIGH: 0xF57C00, Severity.MEDIUM: 0xFBC02D, Severity.LOW: 0x388E3C}
# Discord limits: embed description 4096, field value 1024, title 256.
FIELD_LIMIT = 1024


def _clip(text: str, limit: int = FIELD_LIMIT) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


class Notifier(Protocol):
    async def send(self, result: InvestigationResult) -> None: ...


def build_discord_payload(result: InvestigationResult) -> dict[str, Any]:
    d = result.diagnosis
    evidence = "\n".join(f"• **{e.source}**: {e.finding}" for e in d.evidence)
    actions = "\n".join(f"{i}. {a}" for i, a in enumerate(d.recommended_actions, 1))
    runbook = f"`{d.suggested_runbook.value}` (suggested only, not executed)" if d.suggested_runbook else "none"
    flags = " · needs human" if d.needs_human else ""
    return {
        "username": "incident-agent",
        "allowed_mentions": {"parse": []},  # never let model text ping @everyone
        "embeds": [
            {
                "title": _clip(f"🔎 {result.alert_name} — {d.severity.value.upper()}", 256),
                "description": _clip(d.summary, 4096),
                "color": COLORS[d.severity],
                "fields": [
                    {"name": "Probable cause", "value": _clip(d.probable_cause)},
                    {"name": f"Evidence (confidence {d.confidence:.0%}{flags})", "value": _clip(evidence)},
                    {"name": "Recommended actions", "value": _clip(actions)},
                    {"name": "Runbook", "value": _clip(runbook), "inline": True},
                    {"name": "Investigation", "value": f"{result.steps} turns · {result.provider}", "inline": True},
                    *(
                        [{"name": "Guardrails applied", "value": _clip(", ".join(result.guardrails))}]
                        if result.guardrails
                        else []
                    ),
                ],
                "footer": {"text": f"fingerprint {result.fingerprint}"},
            }
        ],
    }


def format_console(result: InvestigationResult) -> str:
    d = result.diagnosis
    lines = [
        "=" * 72,
        f"DIAGNOSIS  {result.alert_name}  [{d.severity.value}]  fingerprint={result.fingerprint}",
        f"provider={result.provider} steps={result.steps} tools={','.join(result.tool_calls) or '-'}",
        "-" * 72,
        f"Summary:        {d.summary}",
        f"Probable cause: {d.probable_cause}",
        f"Confidence:     {d.confidence:.0%}   needs_human={d.needs_human}",
        "Evidence:",
        *(f"  - [{e.source}] {e.finding}" for e in d.evidence),
        "Recommended actions:",
        *(f"  {i}. {a}" for i, a in enumerate(d.recommended_actions, 1)),
        f"Suggested runbook: {d.suggested_runbook.value if d.suggested_runbook else 'none'} (not executed)",
        *([f"Guardrails applied: {', '.join(result.guardrails)}"] if result.guardrails else []),
        "=" * 72,
    ]
    return "\n".join(lines)


class ConsoleNotifier:
    async def send(self, result: InvestigationResult) -> None:
        print(format_console(result), flush=True)  # noqa: T201 - console output is the feature


class DiscordNotifier:
    def __init__(self, webhook_url: str, transport: httpx.AsyncBaseTransport | None = None):
        self._url = webhook_url
        self._transport = transport

    async def send(self, result: InvestigationResult) -> None:
        async with httpx.AsyncClient(timeout=10, transport=self._transport) as client:
            resp = await client.post(self._url, params={"wait": "true"}, json=build_discord_payload(result))
        if resp.status_code >= 400:
            # Never log the webhook URL: it is a credential.
            raise RuntimeError(f"Discord webhook returned HTTP {resp.status_code}: {resp.text[:200]}")
        logger.info("diagnosis posted to Discord for %s (%s)", result.alert_name, result.fingerprint)


def build_notifier(webhook_url: str) -> Notifier:
    return DiscordNotifier(webhook_url) if webhook_url else ConsoleNotifier()
