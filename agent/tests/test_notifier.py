import httpx
import pytest

from incident_agent.models import Diagnosis, InvestigationResult
from incident_agent.notifier import (
    ConsoleNotifier,
    DiscordNotifier,
    build_discord_payload,
    build_notifier,
)
from tests.conftest import VALID_DIAGNOSIS


def result(**overrides) -> InvestigationResult:
    diagnosis = Diagnosis.model_validate({**VALID_DIAGNOSIS, **overrides})
    return InvestigationResult(
        alert_name="PhpFpmSaturated",
        fingerprint="abc123",
        diagnosis=diagnosis,
        steps=2,
        tool_calls=["get_phpfpm_saturation"],
        provider="scripted",
    )


def test_discord_payload_shape_and_safety():
    payload = build_discord_payload(result())
    embed = payload["embeds"][0]
    assert payload["allowed_mentions"] == {"parse": []}
    assert embed["footer"]["text"] == "fingerprint abc123"
    assert "restart_phpfpm" in embed["fields"][3]["value"]
    assert "not executed" in embed["fields"][3]["value"]


def test_discord_fields_are_clipped_to_limits():
    long = [{"source": "s", "finding": "x" * 400}] * 8
    embed = build_discord_payload(result(evidence=long))["embeds"][0]
    assert all(len(f["value"]) <= 1024 for f in embed["fields"])


async def test_discord_notifier_posts_and_raises_on_error():
    calls = []

    def ok(request):
        calls.append(request)
        return httpx.Response(200, json={"id": "1"})

    await DiscordNotifier("https://discord.example/webhook", transport=httpx.MockTransport(ok)).send(result())
    assert calls[0].url.params["wait"] == "true"

    failing = DiscordNotifier(
        "https://discord.example/webhook",
        transport=httpx.MockTransport(lambda r: httpx.Response(429, text="slow down")),
    )
    with pytest.raises(RuntimeError, match="429") as exc:
        await failing.send(result())
    assert "discord.example" not in str(exc.value)  # webhook URL is a secret


async def test_console_notifier_prints(capsys):
    await ConsoleNotifier().send(result(suggested_runbook=None))
    out = capsys.readouterr().out
    assert "DIAGNOSIS  PhpFpmSaturated" in out
    assert "Suggested runbook: none" in out


def test_build_notifier_picks_console_without_webhook():
    assert isinstance(build_notifier(""), ConsoleNotifier)
    assert isinstance(build_notifier("https://x"), DiscordNotifier)
