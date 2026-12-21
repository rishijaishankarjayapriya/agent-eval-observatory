"""Report export: machine-readable JSON and human-readable Markdown."""
from __future__ import annotations

import json

from .models import EvalRun, GateResult


def run_to_json(run: EvalRun, gate: GateResult | None = None,
                analytics: dict | None = None) -> str:
    payload = {"run": run.to_dict()}
    if gate is not None:
        payload["gate"] = gate.to_dict()
    if analytics is not None:
        payload["analytics"] = analytics
    return json.dumps(payload, indent=2, ensure_ascii=False)


def _fmt(value, suffix="") -> str:
    return "n/a" if value is None else f"{value}{suffix}"


def run_to_markdown(run: EvalRun, gate: GateResult | None = None,
                    analytics: dict | None = None) -> str:
    s = run.summary()
    lines = [
        f"# Eval report — {s['dataset']}@{s['dataset_version']}",
        "",
        f"- Run: `{s['run_id']}`" + (f" ({s['label']})" if s["label"] else ""),
        f"- Dataset hash: `{s['dataset_hash'][:16]}…`",
        f"- Threshold: {s['threshold']}",
        f"- Cases: {s['passed']}/{s['cases']} passed "
        f"(pass rate {s['pass_rate']:.1%}, mean score {s['mean_score']})",
        f"- Mean latency: {_fmt(s['mean_latency_ms'], ' ms')} · "
        f"Total cost: {_fmt(s['total_cost_usd'], ' USD')}",
        "",
        "## Scorer means",
        "",
        "| Scorer | Mean |",
        "|---|---|",
    ]
    lines += [f"| {name} | {value} |" for name, value in s["scorer_means"].items()]
    if gate is not None:
        lines += ["", f"## Regression gate: {gate.verdict}", "",
                  "| Check | Result | Actual | Threshold | Detail |",
                  "|---|---|---|---|---|"]
        lines += [f"| {c.name} | {'✅' if c.passed else '❌'} | {_fmt(c.actual)} "
                  f"| {_fmt(c.threshold)} | {c.message} |" for c in gate.checks]
    lines += ["", "## Cases", "",
              "| Input | Composite | Passed | Output |",
              "|---|---|---|---|"]
    for r in run.results:
        output = r.output.replace("|", "\\|").replace("\n", " ")[:80]
        lines.append(f"| {r.input} | {r.composite} | "
                     f"{'✅' if r.passed else '❌'} | {output} |")
    if analytics and analytics.get("traces"):
        lat = analytics["latency_ms"]
        lines += ["", "## Trace analytics", "",
                  f"- Traces: {analytics['traces']} · error rate "
                  f"{analytics['error_rate']:.1%}",
                  f"- Latency ms: mean {lat['mean']}, p50 {lat['p50']}, "
                  f"p95 {lat['p95']}, p99 {lat['p99']}, max {lat['max']}",
                  f"- Total cost: ${analytics['total_cost_usd']} · "
                  f"tokens: {analytics['total_tokens']}"]
    lines += ["", "_Generated offline by Agent Eval Observatory. "
              "Hallucination scoring is a heuristic grounding signal, "
              "not a factuality guarantee._", ""]
    return "\n".join(lines)
