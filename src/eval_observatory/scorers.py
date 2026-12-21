"""Deterministic, offline scorers behind one small protocol.

Quality scorers (exact / contains / similarity / hallucination) feed the
composite case score. Operational scorers (latency / cost) are reported
alongside and enforced through regression gates, so a fast-but-wrong answer
can never buy its way to a pass. An LLM-as-judge or embedding scorer can
implement the same protocol in production; nothing here calls a network.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

from .errors import ValidationError
from .models import GoldenCase, Score

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_STOPWORDS = frozenset(
    "a an the is are was were be been to of in on for and or with as at by it its "
    "this that you your we our i me my can could should would do does did not no yes "
    "if then than so such into from about over under".split()
)


def tokens(text: str) -> set[str]:
    return set(_TOKEN_RE.findall(text.lower()))


def _normalize(text: str) -> str:
    return " ".join(_TOKEN_RE.findall(text.lower()))


def similarity(a: str, b: str) -> float:
    """Jaccard similarity over word tokens (kept from the original core)."""
    ta, tb = tokens(a), tokens(b)
    return round(len(ta & tb) / len(ta | tb), 4) if ta | tb else 0.0


@dataclass
class CandidateMeta:
    latency_ms: float | None = None
    cost_usd: float | None = None


class Scorer(Protocol):
    name: str
    quality: bool  # True -> counts toward composite; False -> operational only

    def score(self, case: GoldenCase, output: str, meta: CandidateMeta,
              threshold: float) -> Score: ...


class ExactScorer:
    name, quality = "exact", True

    def score(self, case, output, meta, threshold):
        ok = _normalize(output) == _normalize(case.expected_output) and bool(output.strip())
        return Score(self.name, 1.0 if ok else 0.0, ok,
                     "normalized exact match" if ok else "output != expected (normalized)")


class ContainsScorer:
    """All ``must_contain`` phrases present; falls back to expected substring."""

    name, quality = "contains", True

    def score(self, case, output, meta, threshold):
        needles = case.must_contain or [case.expected_output]
        haystack = _normalize(output)
        hits = [n for n in needles if _normalize(n) and _normalize(n) in haystack]
        value = round(len(hits) / len(needles), 4)
        missing = [n for n in needles if n not in hits]
        return Score(self.name, value, value == 1.0,
                     "all required phrases present" if not missing
                     else f"missing: {missing}")


class SimilarityScorer:
    name, quality = "similarity", True

    def score(self, case, output, meta, threshold):
        value = similarity(output, case.expected_output)
        return Score(self.name, value, value >= threshold,
                     f"token Jaccard vs expected = {value}")


class HallucinationScorer:
    """Heuristic grounding check — NOT a factuality guarantee.

    Penalizes content words and (more heavily) numbers in the output that
    appear in none of: expected output, case context, or the input. It flags
    *unsupported* claims for review; paraphrases with new vocabulary score
    lower, which is why it is one signal among several, never the only gate.
    """

    name, quality = "hallucination", True

    def score(self, case, output, meta, threshold):
        if not output.strip():
            return Score(self.name, 0.0, False, "empty output")
        sources = f"{case.expected_output} {case.context} {case.input}"
        supported = tokens(sources)
        content = {t for t in tokens(output) if t not in _STOPWORDS and not t.isdigit()}
        unsupported = sorted(content - supported)
        word_ratio = len(unsupported) / len(content) if content else 0.0
        out_numbers = set(_NUMBER_RE.findall(output))
        bad_numbers = sorted(out_numbers - set(_NUMBER_RE.findall(sources)))
        number_penalty = 0.25 * len(bad_numbers)
        value = round(max(0.0, 1.0 - word_ratio - number_penalty), 4)
        detail = (f"unsupported words {len(unsupported)}/{len(content)}"
                  + (f" e.g. {unsupported[:5]}" if unsupported else "")
                  + (f"; unsupported numbers {bad_numbers}" if bad_numbers else ""))
        return Score(self.name, value, value >= threshold, detail)


class _BudgetScorer:
    quality = False
    unit = ""

    def __init__(self, budget: float):
        if budget <= 0:
            raise ValidationError(f"{self.name} budget must be positive")
        self.budget = budget

    def _value(self, actual: float) -> float:
        return 1.0 if actual <= self.budget else round(self.budget / actual, 4)


class LatencyScorer(_BudgetScorer):
    name, unit = "latency", "ms"

    def score(self, case, output, meta, threshold):
        if meta.latency_ms is None:
            return Score(self.name, None, None, "no latency supplied")
        ok = meta.latency_ms <= self.budget
        return Score(self.name, self._value(meta.latency_ms), ok,
                     f"{meta.latency_ms}ms vs budget {self.budget}ms")


class CostScorer(_BudgetScorer):
    name, unit = "cost", "usd"

    def score(self, case, output, meta, threshold):
        if meta.cost_usd is None:
            return Score(self.name, None, None, "no cost supplied")
        ok = meta.cost_usd <= self.budget
        return Score(self.name, self._value(meta.cost_usd), ok,
                     f"${meta.cost_usd} vs budget ${self.budget}")


def build_scorers(names: list[str], latency_budget_ms: float = 2_000.0,
                  cost_budget_usd: float = 0.05) -> list[Scorer]:
    """Resolve scorer names to instances; unknown names fail loudly."""
    registry: dict[str, Scorer] = {
        "exact": ExactScorer(),
        "contains": ContainsScorer(),
        "similarity": SimilarityScorer(),
        "hallucination": HallucinationScorer(),
        "latency": LatencyScorer(latency_budget_ms),
        "cost": CostScorer(cost_budget_usd),
    }
    unknown = [n for n in names if n not in registry]
    if unknown:
        raise ValidationError(
            f"unknown scorer(s) {unknown}; available: {sorted(registry)}")
    if not names:
        raise ValidationError("at least one scorer is required")
    return [registry[n] for n in names]


QUALITY_SCORERS = ("exact", "contains", "similarity", "hallucination")
ALL_SCORERS = QUALITY_SCORERS + ("latency", "cost")
