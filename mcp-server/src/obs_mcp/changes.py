"""Change events: what changed in the system, and when.

Most incidents follow a change (deploy, config edit, feature flag). Locally the
events are JSON lines pushed to Loki under {job="changes"} by deploy and chaos
scripts; in AWS (phase 2) the same tool reads CloudTrail and ECS/EKS deployments.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any

CHANGE_FIELDS = ("type", "component", "summary", "actor", "ref")
COMPONENT_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,39}$"
# Change summaries come from commit messages and CI: free text that reaches the LLM.
# Keep them short and single-line; the system prompt treats tool output as untrusted.
MAX_CHANGE_FIELD_CHARS = 200
_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


def changes_logql(component: str | None) -> str:
    """Filter by the stream label in Loki, so noisy components cannot push matches past the line limit."""
    if component is None:
        return '{job="changes"}'
    if not re.fullmatch(COMPONENT_PATTERN, component):
        raise ValueError(f"invalid component {component!r}: expected {COMPONENT_PATTERN}")
    return f'{{job="changes", component="{component}"}}'


def _clean(value: Any, max_chars: int) -> str:
    return _CONTROL.sub(" ", str(value)).strip()[: min(max_chars, MAX_CHANGE_FIELD_CHARS)]


def parse_change(ts_ns: str, line: str, max_chars: int) -> dict[str, Any]:
    """Turn one Loki entry into a change record. Non-JSON lines are kept as a summary."""
    when = datetime.fromtimestamp(int(ts_ns) / 1e9, tz=UTC).isoformat(timespec="seconds")
    try:
        payload = json.loads(line)
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        return {"time": when, "type": "unknown", "summary": _clean(line, max_chars)}
    record: dict[str, Any] = {"time": when}
    for field in CHANGE_FIELDS:
        value = payload.get(field)
        if value is not None:
            record[field] = _clean(value, max_chars)
    return record
