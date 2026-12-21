"""End-to-end offline demo: seed -> baseline vs regressed -> gate -> report.

Run: PYTHONPATH=src python examples/demo.py
"""
from eval_observatory import ObservatoryService
from eval_observatory.report import run_to_markdown
from eval_observatory.seed import (ALL_SCORER_NAMES, GOOD_OUTPUTS,
                                   REGRESSED_OUTPUTS, seed_demo)
from eval_observatory.services import GateConfig

service = ObservatoryService()
print("seeded:", seed_demo(service))

baseline = service.evaluate("support-qa", GOOD_OUTPUTS, version="v1",
                            scorer_names=ALL_SCORER_NAMES, label="baseline")
candidate = service.evaluate("support-qa", REGRESSED_OUTPUTS, version="v1",
                             scorer_names=ALL_SCORER_NAMES, label="candidate")
print("baseline :", baseline.summary())
print("candidate:", candidate.summary())
print("regression:", service.regression(baseline, candidate))

gate = service.gate(candidate, baseline,
                    GateConfig(max_mean_latency_ms=2000, max_total_cost_usd=0.05,
                               min_scorer_means={"hallucination": 0.6}))
print("gate:", gate.verdict, [c.name for c in gate.checks if not c.passed], "failed")
print("\n--- Markdown report (candidate) ---\n")
print(run_to_markdown(candidate, gate, service.analytics()))
