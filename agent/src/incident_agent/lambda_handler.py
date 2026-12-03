"""AWS Lambda entrypoint (roadmap phase 2): SQS event -> SNS envelope -> Alertmanager payload.

Kept here so the parsing contract is tested today; the Terraform that wires
Alertmanager -> SNS -> SQS -> this Lambda (with a DLQ) lands in phase 2.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from .config import Settings
from .llm import build_provider
from .models import Alert, AlertmanagerWebhook
from .notifier import build_notifier
from .pipeline import build_pipeline

logger = logging.getLogger(__name__)


def alerts_from_record(record: dict[str, Any]) -> list[Alert]:
    """Parse one SQS record. Raises ValueError (or pydantic.ValidationError) if malformed."""
    body = json.loads(record["body"])
    # Raw message delivery off -> SNS envelope with the payload in "Message".
    payload = json.loads(body["Message"]) if "Message" in body and "Type" in body else body
    return AlertmanagerWebhook.model_validate(payload).alerts


def handler(event: dict[str, Any], _context: Any) -> dict[str, Any]:
    settings = Settings.from_env()
    pipeline = build_pipeline(settings, build_provider(settings), build_notifier(settings.discord_webhook_url))
    failures: list[dict[str, str]] = []

    async def run() -> None:
        for record in event.get("Records", []):
            try:
                alerts = alerts_from_record(record)
            except (KeyError, ValueError) as exc:
                logger.error("malformed SQS record %s: %s", record.get("messageId"), exc)
                failures.append({"itemIdentifier": record.get("messageId", "")})
                continue
            outcomes = [await pipeline.handle(alert) for alert in alerts]
            if "error" in outcomes:
                failures.append({"itemIdentifier": record["messageId"]})

    asyncio.run(run())
    # Partial batch response: only failed messages are retried (and eventually land in the DLQ).
    return {"batchItemFailures": failures}
