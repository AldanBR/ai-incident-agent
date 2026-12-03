"""Re-check an alert against Alertmanager before spending tokens (or, later, remediating).

Webhooks can arrive late, be retried, or describe an alert that already
resolved. Asking Alertmanager "is this fingerprint still active?" is cheap.
"""

from __future__ import annotations

import logging

import httpx

logger = logging.getLogger(__name__)


async def is_still_firing(
    base_url: str,
    fingerprint: str,
    *,
    timeout_seconds: float = 5.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> bool:
    """True if Alertmanager reports the alert as active (not silenced, not inhibited).

    Fails open: if Alertmanager cannot be reached we still investigate, because
    a missed diagnosis is worse than a redundant one. Remediation (phase 3)
    must fail *closed* instead.
    """
    params = {"active": "true", "silenced": "false", "inhibited": "false"}
    try:
        async with httpx.AsyncClient(base_url=base_url, timeout=timeout_seconds, transport=transport) as client:
            resp = await client.get("/api/v2/alerts", params=params)
            resp.raise_for_status()
            alerts = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("alertmanager revalidation failed, assuming still firing: %s", exc)
        return True
    return any(a.get("fingerprint") == fingerprint and a.get("status", {}).get("state") == "active" for a in alerts)
