import unittest
from eval_observatory.core import Observatory
class TestObs(unittest.TestCase):
    def setUp(self):
        self.o=Observatory()
        self.o.add_golden("capital of France","Paris is the capital of France")
        self.o.add_golden("2+2","The answer is 4")
    def test_ingest_and_analytics(self):
        self.o.ingest("chatbot","hi","hello",120,cost_usd=0.001,tokens=50)
        self.o.ingest("chatbot","boom","",900,error="timeout")
        a=self.o.analytics(); self.assertEqual(a["traces"],2); self.assertEqual(a["error_rate"],0.5)
        self.assertEqual(a["latency_ms"]["max"],900)
    def test_evaluation_pass_rate(self):
        r=self.o.evaluate({"capital of France":"Paris is the capital of France","2+2":"banana"})
        self.assertEqual(r["passed"],1); self.assertEqual(r["pass_rate"],0.5)
    def test_regression_detection(self):
        base=self.o.evaluate({"capital of France":"Paris is the capital of France","2+2":"The answer is 4"})
        cand=self.o.evaluate({"capital of France":"London","2+2":"banana"})
        self.assertTrue(Observatory.regression(base,cand)["regressed"])
    def test_negative_latency_rejected(self):
        with self.assertRaises(ValueError): self.o.ingest("a","i","o",-1)
if __name__=="__main__": unittest.main()
