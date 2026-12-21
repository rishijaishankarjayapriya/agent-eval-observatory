import unittest

from eval_observatory.errors import ValidationError
from eval_observatory.models import GoldenCase
from eval_observatory.scorers import (CandidateMeta, build_scorers, similarity)

CASE = GoldenCase("capital of France?", "Paris is the capital of France.",
                  must_contain=["Paris"], context="France is a country in Europe.")


def score_one(name, output, meta=None, case=CASE):
    return build_scorers([name])[0].score(case, output, meta or CandidateMeta(), 0.5)


class TestScorers(unittest.TestCase):
    def test_similarity_bounds(self):
        self.assertEqual(similarity("a b", "a b"), 1.0)
        self.assertEqual(similarity("a", "b"), 0.0)
        self.assertEqual(similarity("", ""), 0.0)

    def test_exact_normalizes_case_and_punctuation(self):
        self.assertTrue(score_one("exact", "paris is the capital of france").passed)
        self.assertFalse(score_one("exact", "Paris").passed)

    def test_contains_uses_must_contain(self):
        self.assertEqual(score_one("contains", "It is Paris, obviously.").value, 1.0)
        missing = score_one("contains", "It is London.")
        self.assertEqual(missing.value, 0.0)
        self.assertIn("Paris", missing.detail)

    def test_contains_partial_credit(self):
        case = GoldenCase("reset?", "Settings then Reset", must_contain=["Settings", "Reset"])
        self.assertEqual(score_one("contains", "Open Settings", case=case).value, 0.5)

    def test_hallucination_grounded_output_scores_high(self):
        self.assertEqual(
            score_one("hallucination", "Paris is the capital of France.").value, 1.0)

    def test_hallucination_flags_invented_number_and_words(self):
        s = score_one("hallucination", "London, founded in 1842, is the capital.")
        self.assertLess(s.value, 0.6)
        self.assertIn("1842", s.detail)

    def test_hallucination_empty_output(self):
        self.assertEqual(score_one("hallucination", "  ").value, 0.0)

    def test_latency_and_cost_budgets(self):
        meta = CandidateMeta(latency_ms=4000, cost_usd=0.10)
        self.assertFalse(score_one("latency", "x", meta).passed)   # budget 2000ms
        self.assertEqual(score_one("latency", "x", meta).value, 0.5)
        self.assertFalse(score_one("cost", "x", meta).passed)      # budget $0.05
        ok = CandidateMeta(latency_ms=500, cost_usd=0.01)
        self.assertTrue(score_one("latency", "x", ok).passed)
        self.assertTrue(score_one("cost", "x", ok).passed)

    def test_operational_scorers_skip_without_data(self):
        s = score_one("latency", "x")
        self.assertIsNone(s.value)
        self.assertIsNone(s.passed)

    def test_unknown_scorer_rejected(self):
        with self.assertRaises(ValidationError):
            build_scorers(["llm-judge-9000"])


if __name__ == "__main__":
    unittest.main()
