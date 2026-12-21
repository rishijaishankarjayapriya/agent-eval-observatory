"""Use the regression gate as a CI step: exit 1 blocks the merge.

Run: PYTHONPATH=src python examples/ci_gate.py [good|regressed]
In real CI, replace GOOD/REGRESSED_OUTPUTS with your agent's live answers
collected against the golden dataset, and load the baseline run from SQLite.
"""
import sys

from eval_observatory import ObservatoryService
from eval_observatory.seed import (ALL_SCORER_NAMES, GOOD_OUTPUTS,
                                   REGRESSED_OUTPUTS, seed_demo)

scenario = sys.argv[1] if len(sys.argv) > 1 else "regressed"
service = ObservatoryService()
seed_demo(service)
baseline = service.evaluate("support-qa", GOOD_OUTPUTS, version="v1",
                            scorer_names=ALL_SCORER_NAMES, label="baseline")
outputs = GOOD_OUTPUTS if scenario == "good" else REGRESSED_OUTPUTS
candidate = service.evaluate("support-qa", outputs, version="v1",
                             scorer_names=ALL_SCORER_NAMES, label=scenario)
gate = service.gate(candidate, baseline)
for check in gate.checks:
    print(f"[{'PASS' if check.passed else 'FAIL'}] {check.name}: {check.message}")
print("gate:", gate.verdict)
raise SystemExit(0 if gate.passed else 1)
