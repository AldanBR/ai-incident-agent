# 0006 — Local webhook + queue mirrors SNS → SQS → Lambda

**Status:** accepted

## Context
In AWS the path is Alertmanager → SNS → SQS (+ DLQ) → Lambda: durable, retried, and
decoupled from the investigation's latency. Locally we want the same semantics with no cloud.

## Decision
The agent's HTTP receiver validates the Alertmanager payload, enqueues alerts on a bounded
queue and returns `202` immediately; worker tasks run the pipeline. The pipeline is
transport-agnostic, and `lambda_handler.py` already parses SQS/SNS envelopes and returns
partial batch failures so failed messages are retried and end up in the DLQ.

## Consequences
Same pipeline code locally and in Lambda. The local queue is in-memory (lost on restart),
which is acceptable for a demo and explicitly fixed by SQS in phase 2.
