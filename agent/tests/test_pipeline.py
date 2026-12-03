from incident_agent.dedupe import Deduplicator
from incident_agent.pipeline import Pipeline
from incident_agent.tools import SUBMIT_TOOL
from tests.conftest import VALID_DIAGNOSIS, FakeTools, SequenceProvider, make_alert, tool_use, turn


class RecordingNotifier:
    def __init__(self, fail: bool = False):
        self.sent = []
        self.fail = fail

    async def send(self, result):
        if self.fail:
            raise RuntimeError("discord down")
        self.sent.append(result)


def pipeline(still_firing=True, notifier=None, provider=None):
    async def firing(_alert):
        return still_firing

    return Pipeline(
        provider=provider or SequenceProvider([turn(tool_use(SUBMIT_TOOL, VALID_DIAGNOSIS))]),
        tools_factory=FakeTools,
        notifier=notifier or RecordingNotifier(),
        dedupe=Deduplicator(ttl_seconds=600),
        still_firing=firing,
        max_steps=3,
    )


async def test_diagnosed_and_notified():
    notifier = RecordingNotifier()
    assert await pipeline(notifier=notifier).handle(make_alert()) == "diagnosed"
    assert notifier.sent[0].fingerprint == "abc123"


async def test_resolved_alerts_are_ignored():
    provider = SequenceProvider([])
    assert await pipeline(provider=provider).handle(make_alert(status="resolved")) == "resolved"
    assert provider.calls == []


async def test_stale_alert_never_reaches_the_model():
    provider = SequenceProvider([])
    assert await pipeline(still_firing=False, provider=provider).handle(make_alert()) == "stale"
    assert provider.calls == []


async def test_duplicates_are_suppressed():
    p = pipeline()
    assert await p.handle(make_alert()) == "diagnosed"
    assert await p.handle(make_alert()) == "duplicate"


async def test_notifier_failure_is_reported_as_error():
    assert await pipeline(notifier=RecordingNotifier(fail=True)).handle(make_alert()) == "error"


async def test_inconclusive_outcome():
    provider = SequenceProvider([turn(tool_use("get_phpfpm_saturation", {}, f"t{i}")) for i in range(5)])
    assert await pipeline(provider=provider).handle(make_alert()) == "inconclusive"


def test_dedupe_expires_after_ttl():
    now = [0.0]
    d = Deduplicator(ttl_seconds=10, clock=lambda: now[0])
    assert d.first_time("a")
    assert not d.first_time("a")
    now[0] = 11
    assert d.first_time("a")


async def test_failed_or_stale_alerts_can_be_retried():
    p = pipeline(notifier=RecordingNotifier(fail=True))
    assert await p.handle(make_alert()) == "error"
    assert await p.handle(make_alert()) == "error"  # not swallowed as "duplicate"

    stale = pipeline(still_firing=False)
    assert await stale.handle(make_alert()) == "stale"
    assert await stale.handle(make_alert()) == "stale"
