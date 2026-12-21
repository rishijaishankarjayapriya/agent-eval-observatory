"""Domain models: traces/spans, versioned golden datasets, eval runs, gates.

Plain dataclasses with validation in ``__post_init__`` and lossless
``to_dict``/``from_dict`` so the same objects round-trip through JSON,
SQLite payloads, the CLI and the optional FastAPI layer unchanged.
"""
from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from enum import Enum

from .errors import ValidationError


def _check_non_negative(name: str, value: float) -> None:
    if value < 0:
        raise ValidationError(f"{name} must be non-negative, got {value}")


def _check_unit(name: str, value: float) -> None:
    if not 0.0 <= value <= 1.0:
        raise ValidationError(f"{name} must be within [0, 1], got {value}")


class SpanStatus(str, Enum):
    OK = "ok"
    ERROR = "error"


@dataclass
class Span:
    """One step inside a trace (retrieval, tool call, LLM call, ...)."""

    name: str
    start_offset_ms: float = 0.0
    duration_ms: float = 0.0
    status: SpanStatus = SpanStatus.OK
    attributes: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValidationError("span name must not be empty")
        _check_non_negative("start_offset_ms", self.start_offset_ms)
        _check_non_negative("duration_ms", self.duration_ms)
        self.status = SpanStatus(self.status)

    @property
    def end_offset_ms(self) -> float:
        return self.start_offset_ms + self.duration_ms

    def to_dict(self) -> dict:
        d = asdict(self)
        d["status"] = self.status.value
        d["end_offset_ms"] = round(self.end_offset_ms, 3)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Span":
        return cls(name=d["name"], start_offset_ms=d.get("start_offset_ms", 0.0),
                   duration_ms=d.get("duration_ms", 0.0), status=d.get("status", "ok"),
                   attributes=d.get("attributes", {}))


@dataclass
class Trace:
    """A single observed agent/LLM invocation."""

    app: str
    input: str
    output: str
    latency_ms: float
    trace_id: str = field(default_factory=lambda: uuid.uuid4().hex[:16])
    cost_usd: float = 0.0
    error: str | None = None
    tokens: int = 0
    model: str | None = None
    app_version: str | None = None
    ts: float = field(default_factory=time.time)
    metadata: dict = field(default_factory=dict)
    spans: list[Span] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.app.strip():
            raise ValidationError("app must not be empty")
        _check_non_negative("latency_ms", self.latency_ms)
        _check_non_negative("cost_usd", self.cost_usd)
        _check_non_negative("tokens", self.tokens)
        self.spans = [s if isinstance(s, Span) else Span.from_dict(s) for s in self.spans]

    @property
    def failed(self) -> bool:
        return self.error is not None or any(s.status is SpanStatus.ERROR for s in self.spans)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["spans"] = [s.to_dict() for s in self.spans]
        d["failed"] = self.failed
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Trace":
        return cls(app=d["app"], input=d["input"], output=d["output"],
                   latency_ms=d["latency_ms"], trace_id=d["trace_id"],
                   cost_usd=d.get("cost_usd", 0.0), error=d.get("error"),
                   tokens=d.get("tokens", 0), model=d.get("model"),
                   app_version=d.get("app_version"), ts=d.get("ts", time.time()),
                   metadata=d.get("metadata", {}),
                   spans=[Span.from_dict(s) for s in d.get("spans", [])])


@dataclass
class GoldenCase:
    """One expected behaviour. ``context`` grounds the hallucination heuristic."""

    input: str
    expected_output: str
    case_id: str = ""
    tags: list[str] = field(default_factory=list)
    must_contain: list[str] = field(default_factory=list)
    context: str = ""
    weight: float = 1.0

    def __post_init__(self) -> None:
        if not self.input.strip():
            raise ValidationError("case input must not be empty")
        if self.weight <= 0:
            raise ValidationError("case weight must be positive")
        if not self.case_id:
            self.case_id = hashlib.sha256(self.input.encode()).hexdigest()[:12]

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "GoldenCase":
        return cls(input=d["input"], expected_output=d["expected_output"],
                   case_id=d.get("case_id", ""), tags=d.get("tags", []),
                   must_contain=d.get("must_contain", []), context=d.get("context", ""),
                   weight=d.get("weight", 1.0))


@dataclass
class Dataset:
    """An immutable, content-hashed snapshot of golden cases."""

    name: str
    version: str
    cases: list[GoldenCase]
    description: str = ""
    created_at: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        if not self.name.strip() or not self.version.strip():
            raise ValidationError("dataset name and version must not be empty")
        self.cases = [c if isinstance(c, GoldenCase) else GoldenCase.from_dict(c)
                      for c in self.cases]
        inputs = [c.input for c in self.cases]
        if len(set(inputs)) != len(inputs):
            raise ValidationError("duplicate case inputs in dataset")

    @property
    def content_hash(self) -> str:
        canonical = json.dumps([c.to_dict() for c in self.cases],
                               sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(canonical.encode()).hexdigest()

    def to_dict(self) -> dict:
        return {"name": self.name, "version": self.version,
                "description": self.description, "created_at": self.created_at,
                "content_hash": self.content_hash, "cases": [c.to_dict() for c in self.cases]}

    @classmethod
    def from_dict(cls, d: dict) -> "Dataset":
        return cls(name=d["name"], version=d["version"],
                   cases=[GoldenCase.from_dict(c) for c in d["cases"]],
                   description=d.get("description", ""), created_at=d.get("created_at", time.time()))


@dataclass
class Score:
    """One scorer's verdict on one case. ``value=None`` means 'not applicable'."""

    scorer: str
    value: float | None
    passed: bool | None
    detail: str = ""

    def __post_init__(self) -> None:
        if self.value is not None:
            _check_unit("score value", self.value)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Score":
        return cls(**d)


@dataclass
class CaseResult:
    case_id: str
    input: str
    expected_output: str
    output: str
    composite: float
    passed: bool
    scores: list[Score] = field(default_factory=list)
    latency_ms: float | None = None
    cost_usd: float | None = None
    tags: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        _check_unit("composite", self.composite)
        self.scores = [s if isinstance(s, Score) else Score.from_dict(s) for s in self.scores]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["scores"] = [s.to_dict() for s in self.scores]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "CaseResult":
        return cls(case_id=d["case_id"], input=d["input"],
                   expected_output=d["expected_output"], output=d["output"],
                   composite=d["composite"], passed=d["passed"],
                   scores=[Score.from_dict(s) for s in d.get("scores", [])],
                   latency_ms=d.get("latency_ms"), cost_usd=d.get("cost_usd"),
                   tags=d.get("tags", []))


@dataclass
class EvalRun:
    """Aggregate result of scoring candidate outputs against one dataset version."""

    dataset_name: str
    dataset_version: str
    dataset_hash: str
    threshold: float
    results: list[CaseResult]
    label: str = ""
    run_id: str = field(default_factory=lambda: uuid.uuid4().hex[:16])
    created_at: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        _check_unit("threshold", self.threshold)
        self.results = [r if isinstance(r, CaseResult) else CaseResult.from_dict(r)
                        for r in self.results]

    @property
    def cases(self) -> int:
        return len(self.results)

    @property
    def passed(self) -> int:
        return sum(r.passed for r in self.results)

    @property
    def pass_rate(self) -> float:
        return round(self.passed / self.cases, 4) if self.cases else 0.0

    @property
    def mean_score(self) -> float:
        return round(sum(r.composite for r in self.results) / self.cases, 4) if self.cases else 0.0

    def scorer_means(self) -> dict[str, float]:
        buckets: dict[str, list[float]] = {}
        for r in self.results:
            for s in r.scores:
                if s.value is not None:
                    buckets.setdefault(s.scorer, []).append(s.value)
        return {k: round(sum(v) / len(v), 4) for k, v in sorted(buckets.items())}

    def summary(self) -> dict:
        lat = [r.latency_ms for r in self.results if r.latency_ms is not None]
        cost = [r.cost_usd for r in self.results if r.cost_usd is not None]
        return {
            "run_id": self.run_id, "label": self.label,
            "dataset": self.dataset_name, "dataset_version": self.dataset_version,
            "dataset_hash": self.dataset_hash, "threshold": self.threshold,
            "created_at": self.created_at, "cases": self.cases, "passed": self.passed,
            "pass_rate": self.pass_rate, "mean_score": self.mean_score,
            "scorer_means": self.scorer_means(),
            "mean_latency_ms": round(sum(lat) / len(lat), 2) if lat else None,
            "total_cost_usd": round(sum(cost), 6) if cost else None,
            "failed_inputs": [r.input for r in self.results if not r.passed],
        }

    def to_dict(self) -> dict:
        d = self.summary()
        d["results"] = [r.to_dict() for r in self.results]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "EvalRun":
        return cls(dataset_name=d["dataset"], dataset_version=d["dataset_version"],
                   dataset_hash=d["dataset_hash"], threshold=d["threshold"],
                   results=[CaseResult.from_dict(r) for r in d["results"]],
                   label=d.get("label", ""), run_id=d["run_id"],
                   created_at=d.get("created_at", time.time()))


@dataclass
class GateCheck:
    name: str
    passed: bool
    actual: float | None
    threshold: float | None
    message: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class GateResult:
    """CI-ready verdict: every check must pass for the gate to pass."""

    passed: bool
    checks: list[GateCheck]
    baseline_run_id: str | None = None
    candidate_run_id: str | None = None

    @property
    def verdict(self) -> str:
        return "PASS" if self.passed else "FAIL"

    def to_dict(self) -> dict:
        return {"passed": self.passed, "verdict": self.verdict,
                "baseline_run_id": self.baseline_run_id,
                "candidate_run_id": self.candidate_run_id,
                "checks": [c.to_dict() for c in self.checks]}
