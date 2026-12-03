import httpx

from incident_agent.alertmanager import is_still_firing


def transport(status: int, body):
    return httpx.MockTransport(lambda req: httpx.Response(status, json=body))


async def test_active_fingerprint_is_still_firing():
    body = [
        {"fingerprint": "abc", "status": {"state": "active"}},
        {"fingerprint": "zzz", "status": {"state": "active"}},
    ]
    assert await is_still_firing("http://am", "abc", transport=transport(200, body))


async def test_missing_or_suppressed_fingerprint_is_not_firing():
    body = [{"fingerprint": "abc", "status": {"state": "suppressed"}}]
    assert not await is_still_firing("http://am", "abc", transport=transport(200, body))
    assert not await is_still_firing("http://am", "nope", transport=transport(200, []))


async def test_fails_open_when_alertmanager_errors():
    assert await is_still_firing("http://am", "abc", transport=transport(500, {"error": "x"}))

    def refuse(_):
        raise httpx.ConnectError("refused")

    assert await is_still_firing("http://am", "abc", transport=httpx.MockTransport(refuse))


async def test_queries_only_active_unsilenced_alerts():
    seen = {}

    def handler(request):
        seen.update(request.url.params)
        return httpx.Response(200, json=[])

    await is_still_firing("http://am", "abc", transport=httpx.MockTransport(handler))
    assert seen == {"active": "true", "silenced": "false", "inhibited": "false"}
