"""Local entrypoint: an Alertmanager webhook receiver with a bounded work queue.

Locally this replaces SNS -> SQS -> Lambda: the HTTP handler only validates
and enqueues (fast 202, so Alertmanager never times out), workers investigate.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator

import uvicorn
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Route

from .config import Settings
from .llm import build_provider
from .models import Alert, AlertmanagerWebhook
from .notifier import build_notifier
from .pipeline import Pipeline, build_pipeline

logger = logging.getLogger("incident_agent")
QUEUE_SIZE = 100
MAX_BODY_BYTES = 256 * 1024


def create_app(pipeline: Pipeline, concurrency: int = 2) -> Starlette:
    queue: asyncio.Queue[Alert] = asyncio.Queue(maxsize=QUEUE_SIZE)

    async def worker() -> None:
        while True:
            alert = await queue.get()
            try:
                await pipeline.handle(alert)
            except Exception:
                logger.exception("worker crashed on %s", alert.fingerprint)
            finally:
                queue.task_done()

    @contextlib.asynccontextmanager
    async def lifespan(_: Starlette) -> AsyncIterator[None]:
        tasks = [asyncio.create_task(worker()) for _ in range(concurrency)]
        yield
        for task in tasks:
            task.cancel()

    async def receive_alerts(request: Request) -> Response:
        body = await request.body()
        if len(body) > MAX_BODY_BYTES:
            return JSONResponse({"error": "payload too large"}, status_code=413)
        try:
            payload = AlertmanagerWebhook.model_validate_json(body)
        except ValidationError as exc:
            return JSONResponse(
                {
                    "error": "invalid Alertmanager payload",
                    "details": exc.errors(include_input=False, include_url=False)[:5],
                },
                status_code=400,
            )
        accepted = 0
        for alert in payload.alerts:
            try:
                queue.put_nowait(alert)
                accepted += 1
            except asyncio.QueueFull:
                logger.error("queue full, dropping alert %s", alert.fingerprint)
        status = 202 if accepted == len(payload.alerts) else 503
        return JSONResponse({"accepted": accepted, "received": len(payload.alerts)}, status_code=status)

    async def healthz(_: Request) -> Response:
        return PlainTextResponse("ok")

    async def metrics(_: Request) -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    app = Starlette(
        routes=[
            Route("/alerts", receive_alerts, methods=["POST"]),
            Route("/healthz", healthz),
            Route("/metrics", metrics),
        ],
        lifespan=lifespan,
    )
    app.state.queue = queue
    return app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    for noisy in ("httpx", "httpx2", "mcp"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    settings = Settings.from_env()
    provider = build_provider(settings)
    notifier = build_notifier(settings.discord_webhook_url)
    logger.info(
        "incident-agent starting: provider=%s max_steps=%d notifier=%s mcp=%s",
        provider.name,
        settings.max_steps,
        type(notifier).__name__,
        settings.mcp_server_url,
    )
    app = create_app(build_pipeline(settings, provider, notifier), settings.worker_concurrency)
    uvicorn.run(app, host="0.0.0.0", port=settings.http_port, log_level="warning")  # noqa: S104


if __name__ == "__main__":
    main()
