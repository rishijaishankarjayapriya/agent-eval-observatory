"""Durable storage with the SQLite backend (stdlib, zero setup).

Run twice: the second run reads back traces/datasets/runs from disk.
Run: PYTHONPATH=src python examples/sqlite_persistence.py
"""
import tempfile
from pathlib import Path

from eval_observatory import ObservatoryService, Settings
from eval_observatory.seed import GOOD_OUTPUTS, seed_demo

db_path = str(Path(tempfile.gettempdir()) / "agent-eval-observatory-demo.db")
service = ObservatoryService(settings=Settings(db_path=db_path))

if not service.repo.list_datasets():
    print("first run — seeding", db_path)
    seed_demo(service)
    run = service.evaluate("support-qa", GOOD_OUTPUTS, version="v1", label="baseline")
    print("saved run", run.run_id)
else:
    print("existing database found at", db_path)

print("datasets:", service.repo.list_datasets())
print("traces:", len(service.repo.list_traces()))
print("runs:", [(r.run_id, r.pass_rate) for r in service.repo.list_runs()])
print("analytics:", service.analytics()["latency_ms"])
service.repo.close()
