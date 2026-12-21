"""Command-line interface: ``python -m eval_observatory <command>``.

Commands: demo, gate, report, analytics, datasets, benchmark, version.
``gate`` exits 1 when the regression gate fails, so it drops into CI as-is.
"""
from __future__ import annotations

import argparse
import json
import sys
import time

from . import __version__
from .config import Settings
from .errors import ObservatoryError
from .logging_setup import configure_logging
from .report import run_to_json, run_to_markdown
from .seed import ALL_SCORER_NAMES, GOOD_OUTPUTS, REGRESSED_OUTPUTS, seed_demo
from .services import GateConfig, ObservatoryService


def _service(args) -> ObservatoryService:
    settings = Settings.from_env()
    if getattr(args, "db", None):
        settings = Settings(db_path=args.db, log_level=settings.log_level)
    configure_logging(settings.log_level, settings.log_json)
    return ObservatoryService(settings=settings)


def _demo_runs(service: ObservatoryService):
    seed_demo(service)
    baseline = service.evaluate("support-qa", GOOD_OUTPUTS, version="v1",
                                scorer_names=ALL_SCORER_NAMES, label="baseline (good)")
    candidate = service.evaluate("support-qa", REGRESSED_OUTPUTS, version="v1",
                                 scorer_names=ALL_SCORER_NAMES, label="candidate (regressed)")
    return baseline, candidate


def cmd_demo(args) -> int:
    service = _service(args)
    baseline, candidate = _demo_runs(service)
    gate = service.gate(candidate, baseline,
                        GateConfig(max_mean_latency_ms=2000, max_total_cost_usd=0.05,
                                   min_scorer_means={"hallucination": 0.6}))
    analytics = service.analytics()
    timeline = service.trace_timeline(service.repo.list_traces()[0].trace_id)
    print("=== Agent Eval Observatory — offline demo (synthetic seed data) ===")
    print(f"Baseline : pass_rate={baseline.pass_rate:.1%} mean={baseline.mean_score}")
    print(f"Candidate: pass_rate={candidate.pass_rate:.1%} mean={candidate.mean_score}")
    print(f"Regression: {service.regression(baseline, candidate)}")
    print(f"Gate verdict: {gate.verdict}")
    for check in gate.checks:
        print(f"  [{'PASS' if check.passed else 'FAIL'}] {check.name}: {check.message}")
    print(f"Analytics: traces={analytics['traces']} error_rate={analytics['error_rate']:.1%} "
          f"p95={analytics['latency_ms']['p95']}ms total_cost=${analytics['total_cost_usd']}")
    print(f"Timeline : trace {timeline['trace_id']} slowest span "
          f"'{timeline['slowest_span']}' of {timeline['span_count']} spans, "
          f"unaccounted {timeline['unaccounted_ms']}ms")
    print(f"Dataset diff v1->v2: {service.diff_datasets('support-qa', 'v1', 'v2')}")
    return 0


def cmd_gate(args) -> int:
    service = _service(args)
    baseline, regressed = _demo_runs(service)
    candidate = baseline if args.scenario == "good" else regressed
    gate = service.gate(candidate, baseline,
                        GateConfig(min_pass_rate=args.min_pass_rate,
                                   max_mean_latency_ms=2000))
    print(json.dumps(gate.to_dict(), indent=2))
    return 0 if gate.passed else 1


def cmd_report(args) -> int:
    service = _service(args)
    baseline, candidate = _demo_runs(service)
    run = baseline if args.scenario == "good" else candidate
    gate = service.gate(run, baseline)
    text = (run_to_json(run, gate, service.analytics()) if args.format == "json"
            else run_to_markdown(run, gate, service.analytics()))
    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(f"wrote {args.output}")
    else:
        print(text)
    return 0


def cmd_analytics(args) -> int:
    service = _service(args)
    if not service.repo.list_traces():
        seed_demo(service)
    print(json.dumps(service.analytics(app=args.app), indent=2))
    return 0


def cmd_datasets(args) -> int:
    service = _service(args)
    if not service.repo.list_datasets():
        seed_demo(service)
    print(json.dumps(service.repo.list_datasets(), indent=2))
    return 0


def cmd_benchmark(args) -> int:
    """Honest local micro-benchmark: measures this machine, claims nothing else."""
    from .models import GoldenCase
    from .storage import InMemoryRepository, SQLiteRepository

    results = {}
    for name, repo in (("in_memory", InMemoryRepository()),
                       ("sqlite_memory", SQLiteRepository(":memory:"))):
        service = ObservatoryService(repository=repo)
        start = time.perf_counter()
        for i in range(args.traces):
            service.ingest("bench", f"question {i}", f"answer {i}", 100 + i % 500,
                           cost_usd=0.001, tokens=50)
        ingest_s = time.perf_counter() - start
        cases = [GoldenCase(f"q{i}", f"the answer is {i}", must_contain=[str(i)])
                 for i in range(args.cases)]
        service.create_dataset("bench", cases, version="v1")
        outputs = {f"q{i}": {"output": f"the answer is {i}", "latency_ms": 300,
                             "cost_usd": 0.001} for i in range(args.cases)}
        start = time.perf_counter()
        run = service.evaluate("bench", outputs, scorer_names=ALL_SCORER_NAMES)
        eval_s = time.perf_counter() - start
        start = time.perf_counter()
        analytics = service.analytics()
        analytics_s = time.perf_counter() - start
        results[name] = {
            "traces_ingested": args.traces,
            "ingest_seconds": round(ingest_s, 4),
            "ingest_per_second": round(args.traces / ingest_s) if ingest_s else None,
            "eval_cases": args.cases, "eval_seconds": round(eval_s, 4),
            "eval_pass_rate": run.pass_rate,
            "analytics_seconds": round(analytics_s, 4),
            "analytics_traces": analytics["traces"],
        }
        repo.close()
    print(json.dumps({"benchmark": "local micro-benchmark (this machine only)",
                      "results": results}, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="eval-observatory",
                                     description="Agent Eval Observatory CLI")
    parser.add_argument("--db", help="SQLite path (default: in-memory / EVAL_OBS_DB_PATH)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("demo", help="seed synthetic data and run the full flow")
    gate = sub.add_parser("gate", help="run regression gate (exit 1 on FAIL)")
    gate.add_argument("--scenario", choices=["good", "regressed"], default="regressed")
    gate.add_argument("--min-pass-rate", type=float, default=0.8)
    report = sub.add_parser("report", help="export an eval report")
    report.add_argument("--format", choices=["json", "markdown"], default="markdown")
    report.add_argument("--scenario", choices=["good", "regressed"], default="regressed")
    report.add_argument("--output", help="write to file instead of stdout")
    analytics = sub.add_parser("analytics", help="trace analytics as JSON")
    analytics.add_argument("--app")
    sub.add_parser("datasets", help="list dataset versions")
    bench = sub.add_parser("benchmark", help="local ingest/eval/analytics timings")
    bench.add_argument("--traces", type=int, default=2000)
    bench.add_argument("--cases", type=int, default=500)
    sub.add_parser("version", help="print version")
    return parser


_COMMANDS = {"demo": cmd_demo, "gate": cmd_gate, "report": cmd_report,
             "analytics": cmd_analytics, "datasets": cmd_datasets,
             "benchmark": cmd_benchmark}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "version":
        print(__version__)
        return 0
    try:
        return _COMMANDS[args.command](args)
    except ObservatoryError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
