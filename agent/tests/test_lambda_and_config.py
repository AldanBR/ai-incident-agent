import json

import pytest

from incident_agent import lambda_handler
from incident_agent.config import Settings
from tests.conftest import make_alert, webhook


def sqs_record(body, message_id="m1"):
    return {"messageId": message_id, "body": json.dumps(body)}


def test_parses_sns_envelope_and_raw_delivery():
    payload = webhook(make_alert())
    envelope = {"Type": "Notification", "Message": json.dumps(payload)}
    assert lambda_handler.alerts_from_record(sqs_record(envelope))[0].fingerprint == "abc123"
    assert lambda_handler.alerts_from_record(sqs_record(payload))[0].name == "PhpFpmSaturated"


def test_handler_reports_partial_batch_failures(monkeypatch):
    class FakePipeline:
        async def handle(self, alert):
            return "error" if alert.fingerprint == "bad" else "diagnosed"

    monkeypatch.setattr(lambda_handler, "build_pipeline", lambda *a: FakePipeline())
    monkeypatch.setenv("LLM_PROVIDER", "scripted")
    event = {
        "Records": [
            sqs_record(webhook(make_alert()), "ok"),
            sqs_record(webhook(make_alert(fingerprint="bad")), "failed"),
            {"messageId": "garbage", "body": "{not json"},
        ]
    }
    assert lambda_handler.handler(event, None) == {
        "batchItemFailures": [{"itemIdentifier": "failed"}, {"itemIdentifier": "garbage"}]
    }


def test_settings_from_env(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "Anthropic")
    monkeypatch.setenv("MAX_STEPS", "5")
    monkeypatch.setenv("REVALIDATE_ALERTS", "false")
    monkeypatch.setenv("ALERTMANAGER_URL", "http://am:9093/")
    s = Settings.from_env()
    assert (s.llm_provider, s.max_steps, s.revalidate_alerts, s.alertmanager_url) == (
        "anthropic",
        5,
        False,
        "http://am:9093",
    )


@pytest.mark.parametrize(("var", "value"), [("LLM_PROVIDER", "gpt"), ("MAX_STEPS", "zero"), ("MAX_STEPS", "0")])
def test_settings_reject_bad_values(monkeypatch, var, value):
    monkeypatch.setenv(var, value)
    with pytest.raises(ValueError):
        Settings.from_env()
