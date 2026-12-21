# API reference

Two surfaces, one service layer: the Python API (stdlib-only) and the
optional FastAPI HTTP API (`pip install -r requirements.txt`, then
`uvicorn app.main:app --reload`, OpenAPI at `/docs`).

## Python API

```python
from eval_observatory import ObservatoryService, Settings, GoldenCase
from eval_observatory.services import GateConfig

service = ObservatoryService(settings=Settings(db_path="observatory.db"))  # or in-memory

service.ingest("support-bot", "capital of France?", "Paris …", latency_ms=420,
               cost_usd=0.0011, tokens=64, model="demo-model",
               spans=[{"name": "llm_call", "start_offset_ms": 100, "duration_ms": 300}])

service.create_dataset("support-qa", [
    GoldenCase("capital of France?", "Paris is the capital of France.",
               must_contain=["Paris"]),
])  # auto-versioned v1, v2, …; immutable once saved

run = service.evaluate("support-qa",
                       {"capital of France?": {"output": "Paris is the capital of France.",
                                                "latency_ms": 420, "cost_usd": 0.0011}},
                       scorer_names=["exact", "contains", "similarity",
                                     "hallucination", "latency", "cost"])
gate = service.gate(run, baseline_run, GateConfig(min_pass_rate=0.8,
                                                  max_mean_latency_ms=2000))
print(run.summary(), gate.verdict)
```

### Scorers

| Scorer | Kind | Meaning |
|---|---|---|
| `exact` | quality | Normalized (case/punctuation-insensitive) exact match |
| `contains` | quality | All `must_contain` phrases present (partial credit); falls back to expected substring |
| `similarity` | quality | Token Jaccard vs expected output |
| `hallucination` | quality | 1 − unsupported-word ratio − 0.25 × unsupported numbers (heuristic grounding signal, not factuality) |
| `latency` | operational | 1.0 within budget, else budget/actual; skipped when no latency supplied |
| `cost` | operational | Same shape against the per-case cost budget |

Composite case score = mean of quality scorers; a case passes at
`composite >= threshold` (default 0.5, `EVAL_OBS_DEFAULT_THRESHOLD`).

### Configuration (`EVAL_OBS_*` env vars)

`DB_PATH`, `DEFAULT_THRESHOLD`, `LATENCY_BUDGET_MS`, `COST_BUDGET_USD`,
`MAX_TEXT_CHARS`, `LOG_LEVEL`, `LOG_JSON`.

### Errors

`ValidationError` (a `ValueError`) for bad input, `NotFoundError` for
missing traces/datasets/runs, `EmptyDatasetError`, `StorageError` for
attempted mutation of an immutable dataset version.

## HTTP API

| Method & path | Purpose |
|---|---|
| `GET /health` | Status, version, trace count, dataset versions |
| `POST /traces` | Ingest a trace (with optional spans) → 201 |
| `GET /traces/{id}` | Fetch one trace |
| `GET /traces/{id}/timeline` | Ordered spans, gaps, slowest span, unaccounted time |
| `GET /analytics?app_name=` | Error rate, latency mean/p50/p95/p99/max, cost, tokens, per-app breakdown |
| `POST /datasets` | Create a dataset version (auto `vN` if omitted) → 201 |
| `GET /datasets` | List dataset versions with case counts and hashes |
| `GET /datasets/{name}?version=` | Fetch a dataset (latest by default) |
| `GET /datasets/{name}/diff?from_version=&to_version=` | Added/removed/changed cases |
| `POST /evaluate` | Score outputs against a dataset version → run (201) |
| `GET /runs?dataset=` | Run summaries |
| `GET /runs/{id}` | Full run with per-case scores |
| `GET /runs/{id}/report.md` | Markdown report |
| `POST /gate` | Regression gate for a candidate run vs optional baseline |

Validation errors return 400, missing resources 404, with the domain error
message as `detail`.

## CLI

```bash
PYTHONPATH=src python -m eval_observatory demo
PYTHONPATH=src python -m eval_observatory gate --scenario regressed   # exits 1
PYTHONPATH=src python -m eval_observatory report --format markdown --output report.md
PYTHONPATH=src python -m eval_observatory analytics
PYTHONPATH=src python -m eval_observatory datasets
PYTHONPATH=src python -m eval_observatory benchmark --traces 2000 --cases 500
PYTHONPATH=src python -m eval_observatory --db observatory.db demo    # durable SQLite
```
