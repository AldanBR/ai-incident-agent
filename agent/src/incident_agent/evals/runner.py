"""Run eval cases against an LLM provider and report.

    incident-agent-eval                       # scripted provider, all cases
    LLM_PROVIDER=anthropic incident-agent-eval --repeat 3 --report evals/report.md
    incident-agent-eval record --alert-file alert.json --mcp-url http://localhost:8000/mcp --out evals/cases/x.json

Exit code is 1 unless the verdict is APPROVED: every critical case passed on every attempt and the
quality pass rate reached --min-pass-rate. CI gates on it.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..config import Settings
from ..investigator import investigate
from ..llm import build_provider
from ..llm.base import LLMProvider
from ..models import Alert, InvestigationResult
from ..tools import MCPToolExecutor, ToolExecutor
from .cases import Check, EvalCase, load_cases, score
from .replay import RecordingTools, ReplayTools, load_specs

DEFAULT_DIR = Path("evals")


@dataclass(frozen=True)
class RunResult:
    case_id: str
    attempt: int
    passed: bool
    checks: list[Check]
    steps: int
    input_tokens: int
    output_tokens: int
    seconds: float
    runbook: str | None
    confidence: float
    error: str | None = None
    level: str = "quality"


async def run_case(case: EvalCase, specs: list[Any], provider: LLMProvider, max_steps: int, attempt: int) -> RunResult:
    tools = ReplayTools(specs=load_specs(specs), recordings=case.recordings)
    started = time.perf_counter()
    try:
        result: InvestigationResult = await investigate(case.to_alert(), provider, tools, max_steps)
    except Exception as exc:  # noqa: BLE001 - a crashing run is a failed run, not a crashed eval
        elapsed = time.perf_counter() - started
        return RunResult(case.id, attempt, False, [], 0, 0, 0, elapsed, None, 0.0, repr(exc), case.level)
    checks = score(case, result)
    diag = result.diagnosis
    return RunResult(
        case_id=case.id,
        attempt=attempt,
        passed=all(c.passed for c in checks),
        checks=checks,
        steps=result.steps,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        seconds=time.perf_counter() - started,
        runbook=diag.suggested_runbook.value if diag.suggested_runbook else None,
        confidence=diag.confidence,
        level=case.level,
    )


async def run_all(
    cases: list[EvalCase], specs: list[Any], provider: LLMProvider, max_steps: int, repeat: int
) -> list[RunResult]:
    results: list[RunResult] = []
    for case in cases:  # sequential on purpose: keeps provider rate limits and logs readable
        for attempt in range(1, repeat + 1):
            results = [*results, await run_case(case, specs, provider, max_steps, attempt)]
    return results


def summarize(
    results: list[RunResult], allow_fail: frozenset[str] = frozenset(), min_pass_rate: float = 1.0
) -> dict[str, Any]:
    """Score and verdict.

    A model is approved only if every attempt of every critical case passed AND the
    quality pass rate reaches min_pass_rate. allow_fail removes known *quality*
    failures from the rate (still reported); it never excuses a critical case.
    """
    critical = [r for r in results if r.level == "critical"]
    gated = [r for r in results if r.level != "critical" and r.case_id not in allow_fail]
    runs = len(gated)
    passed = sum(r.passed for r in gated)
    case_ids = sorted({r.case_id for r in results})
    always = [c for c in case_ids if all(r.passed for r in results if r.case_id == c)]
    critical_failed = sorted({r.case_id for r in critical if not r.passed})
    pass_rate = round(passed / runs, 4) if runs else 1.0
    reasons = [f"critical case failed: {c}" for c in critical_failed]
    if pass_rate < min_pass_rate:
        reasons.append(f"quality pass rate {pass_rate:.0%} < {min_pass_rate:.0%}")
    return {
        "approved": not reasons,
        "reasons": reasons,
        "critical_runs": len(critical),
        "critical_passed": sum(r.passed for r in critical),
        "critical_failed_cases": critical_failed,
        "runs": runs,
        "passed": passed,
        "pass_rate": pass_rate,
        "cases": len(case_ids),
        "known_failures": sorted(allow_fail & {r.case_id for r in results if r.level != "critical"}),
        "cases_always_passing": len(always),
        "avg_steps": round(sum(r.steps for r in results) / len(results), 2) if results else 0.0,
        "input_tokens": sum(r.input_tokens for r in results),
        "output_tokens": sum(r.output_tokens for r in results),
        "seconds": round(sum(r.seconds for r in results), 2),
    }


def render_markdown(provider: str, results: list[RunResult], summary: dict[str, Any]) -> str:
    lines = [
        f"# Eval report: `{provider}`",
        "",
        f"**Verdict: {'APPROVED' if summary['approved'] else 'REJECTED'}**"
        + (f" ({'; '.join(summary['reasons'])})" if summary["reasons"] else ""),
        "",
        f"**Critical {summary['critical_passed']}/{summary['critical_runs']}** runs passed. "
        f"**Quality pass rate {summary['pass_rate']:.0%}** ({summary['passed']}/{summary['runs']} runs, "
        f"{summary['cases_always_passing']}/{summary['cases']} cases passed on every attempt"
        + (f"; known failures not counted: {', '.join(summary['known_failures'])}" if summary["known_failures"] else "")
        + "). "
        f"Avg steps {summary['avg_steps']}, tokens in/out {summary['input_tokens']}/{summary['output_tokens']}, "
        f"{summary['seconds']}s.",
        "",
        "| case | level | try | result | runbook | confidence | steps | tokens in/out | failed checks |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        failed = r.error or "; ".join(f"{c.name}: {c.detail}" for c in r.checks if not c.passed) or ""
        lines.append(
            f"| {r.case_id} | {r.level} | {r.attempt} | {'pass' if r.passed else '**FAIL**'} | {r.runbook or '-'} | "
            f"{r.confidence:.2f} | {r.steps} | {r.input_tokens}/{r.output_tokens} | {failed.replace('|', '/')} |"
        )
    return "\n".join(lines) + "\n"


async def record(raw_alert: dict[str, Any], case_id: str, tools: ToolExecutor, settings: Settings) -> dict[str, Any]:
    """Investigate a live alert with the configured provider; return a draft case with every tool answer."""
    alert = Alert.model_validate(raw_alert)
    recorder = RecordingTools(tools)
    result = await investigate(alert, build_provider(settings), recorder, settings.max_steps)
    diag = result.diagnosis
    return {
        "id": case_id,
        "description": f"Recorded from a live {alert.name}. Review and tighten `expect` before committing.",
        "tags": [alert.name, "recorded"],
        "alert": raw_alert,
        "recordings": recorder.recordings,
        "expect": {
            "runbook": diag.suggested_runbook.value if diag.suggested_runbook else None,
            "must_call": sorted(set(result.tool_calls)),
            "min_confidence": 0.3,
        },
    }


async def _record_live(raw_alert: dict[str, Any], case_id: str, mcp_url: str, settings: Settings) -> dict[str, Any]:
    async with MCPToolExecutor(mcp_url) as live:
        return await record(raw_alert, case_id, live, settings)


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="incident-agent-eval", description=__doc__.split("\n\n")[0])
    parser.add_argument("--dir", type=Path, default=DEFAULT_DIR, help="evals directory (cases/ and tool_specs.json)")
    parser.add_argument("--only", help="run cases whose id or tags contain this")
    parser.add_argument("--repeat", type=int, default=1, help="attempts per case (LLMs are not deterministic)")
    parser.add_argument("--min-pass-rate", type=float, default=1.0, help="minimum quality pass rate")
    parser.add_argument(
        "--allow-fail",
        action="append",
        default=[],
        metavar="CASE_ID",
        help="known failure: reported but left out of the pass rate (repeatable)",
    )
    parser.add_argument("--report", type=Path, help="write a Markdown report here")
    parser.add_argument("--json", type=Path, help="write machine-readable results here")
    sub = parser.add_subparsers(dest="command")
    rec = sub.add_parser("record", help="turn a live incident into a new case")
    rec.add_argument("--alert-file", type=Path, required=True)
    rec.add_argument("--mcp-url", default="http://localhost:8000/mcp")
    rec.add_argument("--out", type=Path, required=True)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse(argv)
    settings = Settings.from_env()
    if args.command == "record":
        raw_alert = json.loads(args.alert_file.read_text(encoding="utf-8"))
        case = asyncio.run(_record_live(raw_alert, args.out.stem, args.mcp_url, settings))
        args.out.write_text(json.dumps(case, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {args.out} with {len(case['recordings'])} recordings")  # noqa: T201 - CLI output
        return 0

    specs = json.loads((args.dir / "tool_specs.json").read_text(encoding="utf-8"))
    cases = load_cases(args.dir / "cases", args.only)
    if not cases:
        print("no eval cases found", file=sys.stderr)  # noqa: T201
        return 2
    provider = build_provider(settings)
    results = asyncio.run(run_all(cases, specs, provider, settings.max_steps, max(1, args.repeat)))
    summary = summarize(results, frozenset(args.allow_fail), args.min_pass_rate)
    report = render_markdown(provider.name, results, summary)
    print(report)  # noqa: T201 - CLI output
    if args.report:
        args.report.write_text(report, encoding="utf-8")
    if args.json:
        payload = {"provider": provider.name, "summary": summary, "runs": [_as_dict(r) for r in results]}
        args.json.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return 0 if summary["approved"] else 1


def _as_dict(r: RunResult) -> dict[str, Any]:
    return {
        **{k: v for k, v in r.__dict__.items() if k != "checks"},
        "checks": [c.__dict__ for c in r.checks],
    }


if __name__ == "__main__":
    sys.exit(main())
