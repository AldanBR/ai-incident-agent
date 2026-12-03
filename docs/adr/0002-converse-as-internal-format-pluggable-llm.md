# 0002 — Bedrock Converse as the internal message format; pluggable LLM providers

**Status:** accepted

## Context
The production target is AWS Bedrock, but the demo must run without an AWS account,
and the model choice should not leak into the agent loop.

## Decision
- The loop speaks **Bedrock Converse** shapes (`toolConfig`, `toolUse`, `toolResult`).
  MCP `list_tools()` is converted once into a Converse `toolConfig`.
- Providers implement one method, `converse(system, messages, tool_config)`, and adapt
  from Converse: **bedrock** (native), **anthropic** (Messages API), **ollama** (local
  `/api/chat` tools), and **scripted** (deterministic playbooks, no model).
- Provider-specific state that must round-trip verbatim (e.g. Anthropic thinking blocks)
  travels in a private `_native` key that other providers strip.

## Consequences
- Switching providers is one env var (`LLM_PROVIDER`). Tests run the real loop with mocked providers.
- `scripted` keeps `make demo` and CI credential-free. It is clearly labelled as not-AI in
  output (`provider=scripted`) and lowers its confidence when tools return no data.
- New provider features beyond the common denominator need care to stay portable.
