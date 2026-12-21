import unittest

from eval_observatory import ObservatoryService, Settings
from eval_observatory.errors import (EmptyDatasetError, NotFoundError,
                                     StorageError, ValidationError)
from eval_observatory.models import GoldenCase, Span
from eval_observatory.seed import (ALL_SCORER_NAMES, GOOD_OUTPUTS,
                                   REGRESSED_OUTPUTS, seed_demo)
from eval_observatory.services import GateConfig, percentile


class TestTracesAndAnalytics(unittest.TestCase):
    def setUp(self):
        self.svc = ObservatoryService()

    def test_percentile_interpolation(self):
        self.assertEqual(percentile([10], 95), 10)
        self.assertAlmostEqual(percentile([0, 100], 50), 50)
        self.assertAlmostEqual(percentile([0, 10, 20, 30], 95), 28.5)

    def test_analytics_empty_and_populated(self):
        self.assertEqual(self.svc.analytics()["traces"], 0)
        self.svc.ingest("a", "i", "o", 100, cost_usd=0.01, tokens=10)
        self.svc.ingest("b", "i", "", 300, error="boom")
        a = self.svc.analytics()
        self.assertEqual(a["traces"], 2)
        self.assertEqual(a["error_rate"], 0.5)
        self.assertEqual(a["latency_ms"]["p50"], 200)
        self.assertEqual(a["by_app"]["a"]["traces"], 1)
        self.assertEqual(self.svc.analytics(app="a")["traces"], 1)

    def test_span_error_marks_trace_failed(self):
        t = self.svc.ingest("a", "i", "o", 100,
                            spans=[Span("tool", 0, 50, status="error")])
        self.assertTrue(t.failed)

    def test_timeline_gaps_and_slowest(self):
        t = self.svc.ingest("a", "i", "o", 1000, spans=[
            Span("llm_call", 200, 600), Span("retrieve", 0, 150)])
        tl = self.svc.trace_timeline(t.trace_id)
        self.assertEqual([s["name"] for s in tl["timeline"]],
                         ["retrieve", "llm_call"])  # sorted by start
        self.assertEqual(tl["timeline"][1]["gap_before_ms"], 50)
        self.assertEqual(tl["slowest_span"], "llm_call")
        self.assertEqual(tl["unaccounted_ms"], 200)

    def test_timeline_unknown_trace(self):
        with self.assertRaises(NotFoundError):
            self.svc.trace_timeline("nope")

    def test_validation_errors(self):
        with self.assertRaises(ValidationError):
            self.svc.ingest("a", "i", "o", -5)
        with self.assertRaises(ValidationError):
            self.svc.ingest("  ", "i", "o", 5)
        small = ObservatoryService(settings=Settings(max_text_chars=3))
        with self.assertRaises(ValidationError):
            small.ingest("a", "toolong", "o", 5)


class TestDatasets(unittest.TestCase):
    def setUp(self):
        self.svc = ObservatoryService()
        self.cases = [GoldenCase("q1", "a1"), GoldenCase("q2", "a2")]

    def test_auto_versioning_and_hash(self):
        v1 = self.svc.create_dataset("d", self.cases)
        v2 = self.svc.create_dataset("d", self.cases + [GoldenCase("q3", "a3")])
        self.assertEqual((v1.version, v2.version), ("v1", "v2"))
        self.assertNotEqual(v1.content_hash, v2.content_hash)
        self.assertEqual(self.svc.repo.get_dataset("d").version, "v2")  # latest
        self.assertEqual(self.svc.repo.list_dataset_versions("d"), ["v1", "v2"])

    def test_immutable_versions(self):
        self.svc.create_dataset("d", self.cases, version="v1")
        self.svc.create_dataset("d", self.cases, version="v1")  # identical: ok
        with self.assertRaises(StorageError):
            self.svc.create_dataset("d", [GoldenCase("q1", "changed")], version="v1")

    def test_empty_and_duplicate_cases_rejected(self):
        with self.assertRaises(EmptyDatasetError):
            self.svc.create_dataset("d", [])
        with self.assertRaises(ValidationError):
            self.svc.create_dataset("d", [GoldenCase("q", "a"), GoldenCase("q", "b")])

    def test_diff(self):
        seed_demo(self.svc)
        diff = self.svc.diff_datasets("support-qa", "v1", "v2")
        self.assertEqual(diff["added"], ["What is the capital of Japan?"])
        self.assertEqual(len(diff["removed"]), 1)
        self.assertEqual(diff["unchanged"], 5)


class TestEvaluateAndGate(unittest.TestCase):
    def setUp(self):
        self.svc = ObservatoryService()
        seed_demo(self.svc)
        self.baseline = self.svc.evaluate("support-qa", GOOD_OUTPUTS, version="v1",
                                          scorer_names=ALL_SCORER_NAMES)
        self.candidate = self.svc.evaluate("support-qa", REGRESSED_OUTPUTS, version="v1",
                                           scorer_names=ALL_SCORER_NAMES)

    def test_baseline_passes_candidate_fails(self):
        self.assertEqual(self.baseline.pass_rate, 1.0)
        self.assertEqual(self.candidate.pass_rate, 0.0)
        self.assertLess(self.candidate.scorer_means()["hallucination"], 0.6)

    def test_missing_output_scores_empty_not_crash(self):
        run = self.svc.evaluate("support-qa", {}, version="v1")
        self.assertEqual(run.pass_rate, 0.0)
        self.assertEqual(run.cases, 6)

    def test_operational_only_scorers_rejected(self):
        with self.assertRaises(ValidationError):
            self.svc.evaluate("support-qa", GOOD_OUTPUTS, version="v1",
                              scorer_names=["latency", "cost"])

    def test_unknown_dataset_and_threshold(self):
        with self.assertRaises(NotFoundError):
            self.svc.evaluate("ghost", {})
        with self.assertRaises(ValidationError):
            self.svc.evaluate("support-qa", {}, version="v1", threshold=1.5)

    def test_gate_pass_and_fail(self):
        good = self.svc.gate(self.baseline, self.baseline)
        self.assertTrue(good.passed)
        bad = self.svc.gate(self.candidate, self.baseline,
                            GateConfig(max_mean_latency_ms=2000,
                                       min_scorer_means={"hallucination": 0.6}))
        self.assertFalse(bad.passed)
        failed = {c.name for c in bad.checks if not c.passed}
        self.assertIn("min_pass_rate", failed)
        self.assertIn("max_mean_drop", failed)
        self.assertIn("max_mean_latency_ms", failed)

    def test_gate_missing_data_fails_closed(self):
        run = self.svc.evaluate("support-qa",
                                {k: v["output"] for k, v in GOOD_OUTPUTS.items()},
                                version="v1")
        gate = self.svc.gate(run, config=GateConfig(max_mean_latency_ms=2000))
        self.assertFalse(gate.passed)  # no latency data -> check cannot pass

    def test_regression_verdicts(self):
        self.assertEqual(self.svc.regression(self.baseline, self.candidate)["verdict"],
                         "REGRESSION")
        self.assertEqual(self.svc.regression(self.baseline, self.baseline)["verdict"],
                         "STABLE")


if __name__ == "__main__":
    unittest.main()
