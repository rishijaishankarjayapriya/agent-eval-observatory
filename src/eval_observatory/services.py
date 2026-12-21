"""Service layer: the only place business rules live.

API, CLI and examples are thin adapters over :class:`ObservatoryService`;
storage and scorers are injected, so every rule is testable offline.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field

from .config import Settings
from .errors import EmptyDatasetError, ValidationError
from .logging_setup import get_logger
from .models import (CaseResult, Dataset, EvalRun, GateCheck, GateResult,
                     GoldenCase, Span, Trace)
from .scorers import CandidateMeta, build_scorers
from .storage import InMemoryRepository, Repository, SQLiteRepository

log = get_logger("services")


def percentile(sorted_values: list[float], pct: float) -> float:
    """Linear-interpolation percentile (same method as numpy's default)."""
    if not sorted_values:
        raise ValidationError("percentile of empty sequence")
    if len(sorted_values) == 1:
        return sorted_values[0]
    rank = (pct / 100) * (len(sorted_values) - 1)
    low, high = int(rank), min(int(rank) + 1, len(sorted_values) - 1)
    frac = rank - low
    return sorted_values[low] * (1 - frac) + sorted_values[high] * frac


@dataclass
class GateConfig:
    """Regression-gate thresholds. ``None`` disables that check."""

    min_pass_rate: float | None = 0.8
    max_mean_drop: float | None = 0.02      # vs baseline mean_score
    max_pass_rate_drop: float | None = 0.05  # vs baseline pass_rate
    max_mean_latency_ms: float | None = None
    max_total_cost_usd: float | None = None
    min_scorer_means: dict[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name in ("min_pass_rate", "max_mean_drop", "max_pass_rate_drop"):
            value = getattr(self, name)
            if value is not None and not 0.0 <= value <= 1.0:
                raise ValidationError(f"{name} must be within [0, 1]")


class ObservatoryService:
    def __init__(self, repository: Repository | None = None,
                 settings: Settings | None = None) -> None:
        self.settings = settings or Settings()
        if repository is not None:
            self.repo = repository
        elif self.settings.db_path:
            self.repo = SQLiteRepository(self.settings.db_path)
        else:
            self.repo = InMemoryRepository()

    # -- traces ---------------------------------------------------------
    def ingest(self, app: str, input: str, output: str, latency_ms: float,
               cost_usd: float = 0.0, error: str | None = None, tokens: int = 0,
               model: str | None = None, app_version: str | None = None,
               metadata: dict | None = None,
               spans: list[Span | dict] | None = None) -> Trace:
        for name, text in (("input", input), ("output", output)):
            if len(text) > self.settings.max_text_chars:
                raise ValidationError(
                    f"{name} exceeds max_text_chars={self.settings.max_text_chars}")
        trace = Trace(app=app, input=input, output=output, latency_ms=latency_ms,
                      cost_usd=cost_usd, error=error, tokens=tokens, model=model,
                      app_version=app_version, metadata=metadata or {},
                      spans=[s if isinstance(s, Span) else Span.from_dict(s)
                             for s in (spans or [])])
        self.repo.add_trace(trace)
        log.info("ingested trace %s app=%s latency=%.0fms failed=%s",
                 trace.trace_id, app, latency_ms, trace.failed)
        return trace

    def trace_timeline(self, trace_id: str) -> dict:
        """Spans ordered on a timeline with gaps and the slowest span called out."""
        trace = self.repo.get_trace(trace_id)
        spans = sorted(trace.spans, key=lambda s: s.start_offset_ms)
        timeline, cursor = [], 0.0
        for span in spans:
            entry = span.to_dict()
            entry["gap_before_ms"] = round(max(0.0, span.start_offset_ms - cursor), 3)
            entry["share_of_trace"] = (round(span.duration_ms / trace.latency_ms, 4)
                                       if trace.latency_ms else None)
            timeline.append(entry)
            cursor = max(cursor, span.end_offset_ms)
        slowest = max(spans, key=lambda s: s.duration_ms, default=None)
        return {"trace_id": trace.trace_id, "app": trace.app,
                "latency_ms": trace.latency_ms, "failed": trace.failed,
                "span_count": len(spans),
                "accounted_ms": round(cursor, 3),
                "unaccounted_ms": round(max(0.0, trace.latency_ms - cursor), 3),
                "slowest_span": slowest.name if slowest else None,
                "timeline": timeline}

    def analytics(self, app: str | None = None,
                  since: float | None = None, until: float | None = None) -> dict:
        rows = self.repo.list_traces(app=app)
        if since is not None:
            rows = [t for t in rows if t.ts >= since]
        if until is not None:
            rows = [t for t in rows if t.ts <= until]
        if not rows:
            return {"traces": 0, "apps": []}
        lat = sorted(t.latency_ms for t in rows)
        errors = sum(1 for t in rows if t.failed)
        by_app: dict[str, dict] = {}
        for name in sorted({t.app for t in rows}):
            sub = [t for t in rows if t.app == name]
            by_app[name] = {
                "traces": len(sub),
                "error_rate": round(sum(t.failed for t in sub) / len(sub), 4),
                "mean_latency_ms": round(statistics.mean(t.latency_ms for t in sub), 1),
                "total_cost_usd": round(sum(t.cost_usd for t in sub), 6),
            }
        return {
            "traces": len(rows),
            "error_rate": round(errors / len(rows), 4),
            "latency_ms": {"mean": round(statistics.mean(lat), 1),
                           "p50": round(percentile(lat, 50), 1),
                           "p95": round(percentile(lat, 95), 1),
                           "p99": round(percentile(lat, 99), 1),
                           "max": lat[-1]},
            "total_cost_usd": round(sum(t.cost_usd for t in rows), 6),
            "mean_cost_usd": round(statistics.mean(t.cost_usd for t in rows), 6),
            "total_tokens": sum(t.tokens for t in rows),
            "apps": sorted(by_app),
            "by_app": by_app,
            "slowest": [{"trace_id": t.trace_id, "app": t.app,
                         "latency_ms": t.latency_ms}
                        for t in sorted(rows, key=lambda t: -t.latency_ms)[:5]],
        }

    # -- datasets -------------------------------------------------------
    def create_dataset(self, name: str, cases: list[GoldenCase | dict],
                       version: str | None = None, description: str = "") -> Dataset:
        """Create an immutable dataset version; auto-increments ``vN`` if omitted."""
        parsed = [c if isinstance(c, GoldenCase) else GoldenCase.from_dict(c) for c in cases]
        if not parsed:
            raise EmptyDatasetError("dataset must contain at least one case")
        if version is None:
            existing = self.repo.list_dataset_versions(name)
            numeric = [int(v.lstrip("vV")) for v in existing if v.lstrip("vV").isdigit()]
            version = f"v{max(numeric, default=0) + 1}"
        dataset = Dataset(name=name, version=version, cases=parsed, description=description)
        self.repo.save_dataset(dataset)
        log.info("dataset %s@%s saved (%d cases, hash %s…)",
                 name, version, len(parsed), dataset.content_hash[:12])
        return dataset

    def diff_datasets(self, name: str, from_version: str, to_version: str) -> dict:
        """Case-level diff between two versions, keyed by case input."""
        old = {c.input: c for c in self.repo.get_dataset(name, from_version).cases}
        new = {c.input: c for c in self.repo.get_dataset(name, to_version).cases}
        changed = [i for i in old.keys() & new.keys()
                   if old[i].to_dict() != new[i].to_dict()]
        return {"dataset": name, "from": from_version, "to": to_version,
                "added": sorted(new.keys() - old.keys()),
                "removed": sorted(old.keys() - new.keys()),
                "changed": sorted(changed),
                "unchanged": len((old.keys() & new.keys())) - len(changed)}

    # -- evaluation -----------------------------------------------------
    def evaluate(self, dataset_name: str, outputs: dict[str, str | dict],
                 version: str | None = None, threshold: float | None = None,
                 scorer_names: list[str] | None = None, label: str = "",
                 persist: bool = True) -> EvalRun:
        """Score candidate outputs against a dataset version.

        ``outputs`` maps case input -> answer string, or ->
        ``{"output": ..., "latency_ms": ..., "cost_usd": ...}`` when
        operational scorers/gates should see latency and cost.
        Missing inputs score as empty answers (and fail), never crash.
        """
        threshold = self.settings.default_threshold if threshold is None else threshold
        if not 0.0 <= threshold <= 1.0:
            raise ValidationError("threshold must be within [0, 1]")
        dataset = self.repo.get_dataset(dataset_name, version)
        if not dataset.cases:
            raise EmptyDatasetError(f"dataset {dataset_name!r} has no cases")
        scorers = build_scorers(scorer_names or ["similarity"],
                                self.settings.latency_budget_ms,
                                self.settings.cost_budget_usd)
        quality = [s for s in scorers if s.quality]
        if not quality:
            raise ValidationError("at least one quality scorer is required "
                                  "(latency/cost alone cannot pass a case)")
        results: list[CaseResult] = []
        for case in dataset.cases:
            raw = outputs.get(case.input, "")
            if isinstance(raw, dict):
                output = str(raw.get("output", ""))
                meta = CandidateMeta(latency_ms=raw.get("latency_ms"),
                                     cost_usd=raw.get("cost_usd"))
            else:
                output, meta = str(raw), CandidateMeta()
            scores = [s.score(case, output, meta, threshold) for s in scorers]
            quality_values = [sc.value for sc, s in zip(scores, scorers)
                              if s.quality and sc.value is not None]
            composite = round(sum(quality_values) / len(quality_values), 4)
            results.append(CaseResult(
                case_id=case.case_id, input=case.input,
                expected_output=case.expected_output, output=output,
                composite=composite, passed=composite >= threshold, scores=scores,
                latency_ms=meta.latency_ms, cost_usd=meta.cost_usd, tags=case.tags))
        run = EvalRun(dataset_name=dataset.name, dataset_version=dataset.version,
                      dataset_hash=dataset.content_hash, threshold=threshold,
                      results=results, label=label)
        if persist:
            self.repo.save_run(run)
        log.info("eval run %s %s@%s pass_rate=%.3f mean=%.3f",
                 run.run_id, dataset.name, dataset.version, run.pass_rate, run.mean_score)
        return run

    # -- regression gates ----------------------------------------------
    @staticmethod
    def regression(baseline: EvalRun | dict, candidate: EvalRun | dict) -> dict:
        """Lightweight delta summary (original API, kept compatible)."""
        def mean_of(run) -> float:
            return run.mean_score if isinstance(run, EvalRun) else run["mean_score"]
        delta = round(mean_of(candidate) - mean_of(baseline), 4)
        return {"baseline_mean": mean_of(baseline), "candidate_mean": mean_of(candidate),
                "delta": delta, "regressed": delta < -0.02,
                "verdict": "REGRESSION" if delta < -0.02
                           else "IMPROVED" if delta > 0.02 else "STABLE"}

    def gate(self, candidate: EvalRun, baseline: EvalRun | None = None,
             config: GateConfig | None = None) -> GateResult:
        """Full CI gate: absolute floors plus (optional) baseline-relative drops."""
        cfg = config or GateConfig()
        checks: list[GateCheck] = []

        def add(name, actual, threshold, passed, message):
            checks.append(GateCheck(name, bool(passed), actual, threshold, message))

        if cfg.min_pass_rate is not None:
            add("min_pass_rate", candidate.pass_rate, cfg.min_pass_rate,
                candidate.pass_rate >= cfg.min_pass_rate,
                f"pass_rate {candidate.pass_rate} >= {cfg.min_pass_rate}")
        if baseline is not None and cfg.max_mean_drop is not None:
            drop = round(baseline.mean_score - candidate.mean_score, 4)
            add("max_mean_drop", drop, cfg.max_mean_drop, drop <= cfg.max_mean_drop,
                f"mean_score drop {drop} <= {cfg.max_mean_drop} "
                f"({baseline.mean_score} -> {candidate.mean_score})")
        if baseline is not None and cfg.max_pass_rate_drop is not None:
            drop = round(baseline.pass_rate - candidate.pass_rate, 4)
            add("max_pass_rate_drop", drop, cfg.max_pass_rate_drop,
                drop <= cfg.max_pass_rate_drop,
                f"pass_rate drop {drop} <= {cfg.max_pass_rate_drop}")
        summary = candidate.summary()
        if cfg.max_mean_latency_ms is not None:
            actual = summary["mean_latency_ms"]
            add("max_mean_latency_ms", actual, cfg.max_mean_latency_ms,
                actual is not None and actual <= cfg.max_mean_latency_ms,
                f"mean latency {actual}ms <= {cfg.max_mean_latency_ms}ms"
                if actual is not None else "no latency data supplied")
        if cfg.max_total_cost_usd is not None:
            actual = summary["total_cost_usd"]
            add("max_total_cost_usd", actual, cfg.max_total_cost_usd,
                actual is not None and actual <= cfg.max_total_cost_usd,
                f"total cost ${actual} <= ${cfg.max_total_cost_usd}"
                if actual is not None else "no cost data supplied")
        means = candidate.scorer_means()
        for scorer, floor in sorted(cfg.min_scorer_means.items()):
            actual = means.get(scorer)
            add(f"min_scorer_mean:{scorer}", actual, floor,
                actual is not None and actual >= floor,
                f"{scorer} mean {actual} >= {floor}" if actual is not None
                else f"scorer {scorer!r} was not run")
        result = GateResult(passed=all(c.passed for c in checks), checks=checks,
                            baseline_run_id=baseline.run_id if baseline else None,
                            candidate_run_id=candidate.run_id)
        log.info("gate %s for run %s (%d checks)", result.verdict,
                 candidate.run_id, len(checks))
        return result
