from starlette.testclient import TestClient

from incident_agent.app import create_app
from tests.conftest import make_alert, webhook


class RecordingPipeline:
    def __init__(self):
        self.handled = []

    async def handle(self, alert):
        self.handled.append(alert)
        return "diagnosed"


def test_valid_webhook_is_accepted_and_processed():
    pipeline = RecordingPipeline()
    with TestClient(create_app(pipeline, concurrency=1)) as client:
        resp = client.post("/alerts", json=webhook(make_alert(), make_alert(fingerprint="def")))
        assert resp.status_code == 202
        assert resp.json() == {"accepted": 2, "received": 2}
        # Let the background worker drain the queue.
        client.portal.call(client.app.state.queue.join)
    assert [a.fingerprint for a in pipeline.handled] == ["abc123", "def"]


def test_invalid_payload_is_rejected():
    with TestClient(create_app(RecordingPipeline())) as client:
        assert client.post("/alerts", json={"status": "firing", "alerts": []}).status_code == 400
        assert client.post("/alerts", content=b"not json").status_code == 400
        assert client.post("/alerts", content=b"x" * 300_000).status_code == 413


def test_health_and_metrics():
    with TestClient(create_app(RecordingPipeline())) as client:
        assert client.get("/healthz").text == "ok"
        assert "incident_agent_alerts_received_total" in client.get("/metrics").text
