import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout

from eval_observatory import ObservatoryService, Settings, SQLiteRepository
from eval_observatory.cli import main as cli_main
from eval_observatory.errors import ValidationError
from eval_observatory.report import run_to_json, run_to_markdown
from eval_observatory.seed import GOOD_OUTPUTS, seed_demo


class TestSQLiteStorage(unittest.TestCase):
    def test_round_trip_through_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "obs.db")
            svc = ObservatoryService(repository=SQLiteRepository(path))
            seed_demo(svc)
            run = svc.evaluate("support-qa", GOOD_OUTPUTS, version="v1")
            svc.repo.close()

            reopened = ObservatoryService(repository=SQLiteRepository(path))
            self.assertEqual(len(reopened.repo.list_traces()), 8)
            self.assertEqual(reopened.repo.list_dataset_versions("support-qa"),
                             ["v1", "v2"])
            loaded = reopened.repo.get_run(run.run_id)
            self.assertEqual(loaded.pass_rate, 1.0)
            self.assertEqual(loaded.dataset_hash, run.dataset_hash)
            trace = reopened.repo.list_traces(app="docs-agent")[0]
            self.assertEqual(len(trace.spans), 3)
            reopened.repo.close()

    def test_settings_from_env_and_db_wiring(self):
        settings = Settings.from_env({"EVAL_OBS_DB_PATH": ":memory:",
                                      "EVAL_OBS_DEFAULT_THRESHOLD": "0.7",
                                      "EVAL_OBS_LOG_JSON": "true"})
        self.assertEqual(settings.default_threshold, 0.7)
        self.assertTrue(settings.log_json)
        svc = ObservatoryService(settings=settings)
        self.assertIsInstance(svc.repo, SQLiteRepository)
        with self.assertRaises(ValidationError):
            Settings.from_env({"EVAL_OBS_DEFAULT_THRESHOLD": "banana"})
        with self.assertRaises(ValidationError):
            Settings(default_threshold=2.0)


class TestReports(unittest.TestCase):
    def setUp(self):
        self.svc = ObservatoryService()
        seed_demo(self.svc)
        self.run = self.svc.evaluate("support-qa", GOOD_OUTPUTS, version="v1",
                                     label="baseline")
        self.gate = self.svc.gate(self.run, self.run)

    def test_json_report(self):
        payload = json.loads(run_to_json(self.run, self.gate, self.svc.analytics()))
        self.assertEqual(payload["run"]["pass_rate"], 1.0)
        self.assertEqual(payload["gate"]["verdict"], "PASS")
        self.assertEqual(payload["analytics"]["traces"], 8)

    def test_markdown_report(self):
        md = run_to_markdown(self.run, self.gate, self.svc.analytics())
        self.assertIn("# Eval report — support-qa@v1", md)
        self.assertIn("Regression gate: PASS", md)
        self.assertIn("heuristic", md)  # honesty note ships in every report


class TestCli(unittest.TestCase):
    def run_cli(self, argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli_main(argv)
        return code, buf.getvalue()

    def test_demo_and_version(self):
        code, out = self.run_cli(["demo"])
        self.assertEqual(code, 0)
        self.assertIn("Gate verdict: FAIL", out)  # regressed candidate in demo
        code, out = self.run_cli(["version"])
        self.assertEqual(code, 0)
        self.assertTrue(out.strip())

    def test_gate_exit_codes(self):
        self.assertEqual(self.run_cli(["gate", "--scenario", "good"])[0], 0)
        self.assertEqual(self.run_cli(["gate", "--scenario", "regressed"])[0], 1)

    def test_report_and_benchmark(self):
        code, out = self.run_cli(["report", "--format", "json"])
        self.assertEqual(code, 0)
        self.assertIn('"gate"', out)
        code, out = self.run_cli(["benchmark", "--traces", "50", "--cases", "20"])
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["results"]["in_memory"]["eval_pass_rate"], 1.0)
        self.assertEqual(payload["results"]["sqlite_memory"]["traces_ingested"], 50)


class TestOptionalFastApiLayer(unittest.TestCase):
    def test_app_module_imports_without_fastapi_requirement(self):
        # Whether or not FastAPI is installed, importing must not crash and
        # must honestly report availability.
        import importlib.util
        import pathlib
        spec = importlib.util.spec_from_file_location(
            "observatory_app_main",
            pathlib.Path(__file__).parent.parent / "app" / "main.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertIsInstance(module.FASTAPI_AVAILABLE, bool)
        if module.FASTAPI_AVAILABLE:
            paths = {r.path for r in module.app.routes}
            self.assertTrue({"/health", "/traces", "/evaluate", "/gate"} <= paths)
        else:
            self.assertIsNone(module.app)


if __name__ == "__main__":
    unittest.main()
