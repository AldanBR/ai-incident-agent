"""One alert, end to end: filter -> dedupe -> revalidate -> investigate -> notify.

Transport-agnostic: the local HTTP receiver and the AWS Lambda handler both call this.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass

from .alertmanager import is_still_firing
from .dedupe import Deduplicator
from .investigator import investigate
from .llm.base import LLMProvider
from .metrics import ALERTS_RECEIVED, INVESTIGATION_DURATION, INVESTIGATIONS
from .models import Alert
from .notifier import Notifier
from .tools import ToolExecutor

logger = logging.getLogger(__name__)

StillFiring = Callable[[Alert], Awaitable[bool]]
ToolsFactory = Callable[[], AbstractAsyncContextManager[ToolExecutor]]


@dataclass
class Pipeline:
    provider: LLMProvider
    tools_factory: ToolsFactory
    notifier: Notifier
    dedupe: Deduplicator
    still_firing: StillFiring
    max_steps: int

    async def handle(self, alert: Alert) -> str:
        """Process one alert and return the outcome label (also exported as a metric)."""
        ALERTS_RECEIVED.labels(status=alert.status).inc()
        outcome = await self._handle(alert)
        INVESTIGATIONS.labels(outcome=outcome).inc()
        logger.info("alert=%s fingerprint=%s outcome=%s", alert.name, alert.fingerprint, outcome)
        return outcome

    async def _handle(self, alert: Alert) -> str:
        if not alert.is_firing:
            return "resolved"
        key = f"{alert.fingerprint}:{alert.starts_at.isoformat()}"
        if not self.dedupe.first_time(key):
            return "duplicate"
        if not await self.still_firing(alert):
            self.dedupe.forget(key)  # a later re-fire deserves a fresh look
            return "stale"
        started = time.perf_counter()
        try:
            async with self.tools_factory() as tools:
                result = await investigate(alert, self.provider, tools, self.max_steps)
            await self.notifier.send(result)
        except Exception:
            logger.exception("investigation failed for %s (%s)", alert.name, alert.fingerprint)
            self.dedupe.forget(key)  # let Alertmanager's next re-send retry it
            return "error"
        finally:
            INVESTIGATION_DURATION.observe(time.perf_counter() - started)
        return "inconclusive" if result.inconclusive else "diagnosed"


def build_pipeline(settings, provider: LLMProvider, notifier: Notifier) -> Pipeline:
    from .tools import MCPToolExecutor

    async def still_firing(alert: Alert) -> bool:
        if not settings.revalidate_alerts:
            return True
        return await is_still_firing(settings.alertmanager_url, alert.fingerprint)

    return Pipeline(
        provider=provider,
        tools_factory=lambda: MCPToolExecutor(settings.mcp_server_url),
        notifier=notifier,
        dedupe=Deduplicator(settings.dedupe_ttl_seconds),
        still_firing=still_firing,
        max_steps=settings.max_steps,
    )
