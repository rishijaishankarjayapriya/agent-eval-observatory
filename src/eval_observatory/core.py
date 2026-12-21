"""Backwards-compatible facade over the service layer.

The original single-file core exposed ``Observatory`` with ``ingest`` /
``add_golden`` / ``evaluate`` / ``regression`` / ``analytics`` returning plain
dicts. That API still works unchanged; new code should use
:class:`eval_observatory.services.ObservatoryService` directly.
"""
from __future__ import annotations

from .models import GoldenCase, Trace  # noqa: F401  (re-exported)
from .scorers import similarity  # noqa: F401  (re-exported)
from .services import ObservatoryService

_DEFAULT_DATASET = "default"


class Observatory:
    def __init__(self, service: ObservatoryService | None = None) -> None:
        self.service = service or ObservatoryService()
        self._golden: list[GoldenCase] = []

    @property
    def traces(self) -> list[Trace]:
        return self.service.repo.list_traces()

    @property
    def golden(self) -> list[dict]:
        return [{"input": c.input, "expected_output": c.expected_output, "tags": c.tags}
                for c in self._golden]

    def ingest(self, app: str, input: str, output: str, latency_ms: float,
               cost_usd: float = 0.0, error: str | None = None, tokens: int = 0,
               metadata: dict | None = None) -> dict:
        trace = self.service.ingest(app, input, output, latency_ms, cost_usd=cost_usd,
                                    error=error, tokens=tokens, metadata=metadata)
        return trace.to_dict()

    def add_golden(self, input: str, expected_output: str,
                   tags: list[str] | None = None) -> dict:
        case = GoldenCase(input, expected_output, tags=tags or [])
        self._golden = [c for c in self._golden if c.input != input] + [case]
        return {"input": input, "expected_output": expected_output, "tags": tags or []}

    def evaluate(self, outputs: dict[str, str], threshold: float = 0.5) -> dict:
        if not self._golden:
            raise ValueError("golden dataset is empty")
        # Snapshot current golden cases as a new immutable version each call,
        # so repeated add_golden/evaluate cycles never mutate history.
        dataset = self.service.create_dataset(_DEFAULT_DATASET, list(self._golden))
        run = self.service.evaluate(_DEFAULT_DATASET, outputs,
                                    version=dataset.version, threshold=threshold)
        summary = run.summary()
        return {"cases": summary["cases"], "passed": summary["passed"],
                "pass_rate": summary["pass_rate"], "mean_score": summary["mean_score"],
                "results": [{"input": r.input, "score": r.composite, "passed": r.passed}
                            for r in run.results]}

    @staticmethod
    def regression(baseline: dict, candidate: dict) -> dict:
        return ObservatoryService.regression(baseline, candidate)

    def analytics(self, app: str | None = None) -> dict:
        return self.service.analytics(app=app)
