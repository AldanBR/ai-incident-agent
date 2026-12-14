"""Data contracts: what comes in (Alertmanager) and what goes out (Diagnosis)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class Alert(BaseModel):
    """One alert from an Alertmanager webhook (payload version 4)."""

    model_config = ConfigDict(extra="ignore")

    status: str
    labels: dict[str, str]
    annotations: dict[str, str] = Field(default_factory=dict)
    starts_at: datetime = Field(alias="startsAt")
    fingerprint: str = Field(min_length=1, max_length=64)
    generator_url: str = Field(default="", alias="generatorURL")

    @property
    def name(self) -> str:
        return self.labels.get("alertname", "unknown")

    @property
    def is_firing(self) -> bool:
        return self.status == "firing"


class AlertmanagerWebhook(BaseModel):
    model_config = ConfigDict(extra="ignore")

    version: str = "4"
    status: str
    receiver: str = ""
    alerts: list[Alert] = Field(min_length=1, max_length=50)


class Severity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Runbook(StrEnum):
    """Allowlisted remediations. The agent may only *suggest* one of these;
    execution (SSM, cooldowns, dry-run, human approval) is roadmap phase 3."""

    RESTART_PHPFPM = "restart_phpfpm"
    RESTART_NGINX = "restart_nginx"
    RELOAD_NGINX_LAST_GOOD_CONFIG = "reload_nginx_last_good_config"
    CLEANUP_TMP_FILES = "cleanup_tmp_files"


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str = Field(description="Tool or data source the finding came from", max_length=80)
    finding: str = Field(description="What the data showed, with numbers", max_length=400)


class Diagnosis(BaseModel):
    """Structured output of an investigation. Validated before it is posted anywhere."""

    model_config = ConfigDict(extra="forbid")

    summary: str = Field(description="One or two sentences for the on-call engineer", max_length=400)
    probable_cause: str = Field(description="Most likely root cause, stated plainly", max_length=600)
    confidence: float = Field(description="0.0-1.0 confidence in probable_cause", ge=0, le=1)
    severity: Severity
    evidence: list[Evidence] = Field(min_length=1, max_length=8)
    recommended_actions: list[str] = Field(min_length=1, max_length=5)
    # Required but nullable: models must make an explicit choice. Optional fields with a
    # default are routinely skipped by smaller models (found by evals with Qwen 2.5 7B).
    suggested_runbook: Runbook | None = Field(
        description="Required. The allowlisted runbook that would fix this, or null if none applies. "
        "Put the runbook name here, not in recommended_actions."
    )
    needs_human: bool = Field(description="True if a human must decide before any remediation")


class InvestigationResult(BaseModel):
    alert_name: str
    fingerprint: str
    diagnosis: Diagnosis
    steps: int
    tool_calls: list[str]
    provider: str
    inconclusive: bool = False
    input_tokens: int = 0
    output_tokens: int = 0
    # Code-level guardrails that changed the model's diagnosis (see guardrails.py).
    guardrails: list[str] = Field(default_factory=list)
