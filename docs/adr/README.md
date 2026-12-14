# Architecture Decision Records

Short records of the decisions that shape this project: context, decision, consequences.

| # | Decision |
|---|----------|
| [0001](0001-mcp-as-the-agents-only-read-path.md) | MCP server is the agent's only read path |
| [0002](0002-converse-as-internal-format-pluggable-llm.md) | Bedrock Converse as the internal message format; pluggable LLM providers |
| [0003](0003-revalidate-before-acting.md) | Revalidate alerts before investigating (fail open) and before remediating (fail closed) |
| [0004](0004-structured-output-via-submit-tool.md) | Structured diagnosis via a `submit_diagnosis` tool validated with Pydantic |
| [0005](0005-deterministic-first-ai-for-ambiguity.md) | Deterministic automation first; AI for the ambiguous; remediation is allowlisted |
| [0006](0006-local-webhook-mirrors-sns-sqs-lambda.md) | Local webhook + queue mirrors SNS → SQS → Lambda |
| [0007](0007-change-context-as-first-class-evidence.md) | Change context (`get_recent_changes`) is first-class evidence |
| [0008](0008-offline-evals-by-replaying-mcp.md) | Offline evals by replaying recorded MCP outputs |
| [0009](0009-guardrails-in-code-and-model-approval-gate.md) | Guardrails enforced in code; critical/quality cases and an APPROVED/REJECTED gate for models |
