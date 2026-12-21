# Agent Eval Observatory

![Python](https://img.shields.io/badge/Python-3.11%2B-blue)
![Core](https://img.shields.io/badge/core-stdlib--only-success)
![FastAPI](https://img.shields.io/badge/FastAPI-optional-009688)
![Docker](https://img.shields.io/badge/Docker-ready-2496ED)
![Tests](https://img.shields.io/badge/tests-39%20passing-green)
![License](https://img.shields.io/badge/license-MIT-lightgrey)

**Stop shipping agents blind.** Agent Eval Observatory is an offline-first
evaluation and observability platform for LLM/agent applications: ingest
traces with spans, score candidate outputs against immutable, versioned
golden datasets, and block regressions in CI with explicit quality, latency
and cost gates — no API keys, no network, no heavy dependencies. The core is
pure Python stdlib; FastAPI is an optional adapter.

![Dashboard mockup (synthetic demo data)](assets/dashboard.svg)

## Why it matters

Prompt, model and retrieval changes are the highest-frequency, least-tested
changes in an AI product. Without a golden dataset and a regression gate,
every "improvement" is a vibe — and silent quality drops (wrong facts,
invented numbers, 3× latency, 5× cost) reach users first. This project makes
agent quality a measurable, reproducible, CI-enforceable property:

- **Reproducible evals** — every run pins dataset name + version + SHA-256
  content hash; dataset versions are immutable once saved.
- **Multi-signal scoring** — exact, contains, similarity and a hallucination
  grounding heuristic for quality; latency and cost gated separately so a
  fast-but-wrong answer can never buy a pass.
- **Fail-closed gates** — missing data fails the check instead of silently
  passing; the CLI gate exits `1`, so it drops into any CI pipeline.
- **Trace observability** — spans, timelines with gaps/slowest-span,
  error rate, latency p50/p95/p99, cost and token analytics per app.

## Feature matrix

| Capability | Status | Notes |
|---|---|---|
| Trace ingestion (latency, cost, tokens, model, metadata, spans) | ✅ | Validated domain model, typed errors |
| Trace timeline | ✅ | Ordered spans, gaps, slowest span, unaccounted time |
| Analytics | ✅ | Error rate, mean/p50/p95/p99/max latency, cost, tokens, per-app |
| Golden datasets | ✅ | Immutable versions, auto `vN`, content hash, case-level diff |
| Scorers | ✅ | exact · contains · similarity · hallucination heuristic · latency · cost |
| Regression gates | ✅ | Pass-rate floor, mean/pass-rate drop vs baseline, latency/cost caps, per-scorer floors |
| Persistence | ✅ | Repository protocol: in-memory + SQLite (stdlib) |
| Report export | ✅ | JSON + Markdown (run, gate, analytics) |
| CLI | ✅ | `demo`, `gate`, `report`, `analytics`, `datasets`, `benchmark`, `version` |
| HTTP API | ✅ optional | FastAPI adapter; imports cleanly without FastAPI installed |
| Config & logging | ✅ | `EVAL_OBS_*` env vars, structured (JSON) logging |
| LLM-as-judge / embedding scorers | 🗺 roadmap | Same `Scorer` protocol |
| Postgres/ClickHouse, alerting, hosted dashboard | 🗺 roadmap | Same `Repository` protocol; not claimed today |

## Architecture

![Architecture](assets/architecture.svg)

```mermaid
flowchart LR
  A[Agent apps] -->|traces + spans| B[CLI / FastAPI adapters]
  D[Golden datasets<br/>versioned + hashed] --> S[ObservatoryService]
  B --> S
  S --> SC[Scorers<br/>quality + operational]
  S --> R[(Repository<br/>in-memory / SQLite)]
  S --> G[Regression gate<br/>CI exit code]
  S --> REP[Reports<br/>JSON / Markdown]
```

```mermaid
sequenceDiagram
    participant App as Agent app
    participant API as CLI / FastAPI
    participant Svc as ObservatoryService
    participant Repo as Repository
    App->>API: POST /traces (latency, cost, spans)
    API->>Svc: ingest(...)
    Svc->>Repo: add_trace
    App->>API: POST /evaluate (dataset, outputs)
    Svc->>Repo: get_dataset(name, version)
    Svc->>Svc: scorers → composite → pass/fail
    Svc->>Repo: save_run (pins dataset hash)
    App->>API: POST /gate (candidate vs baseline)
    Svc-->>App: PASS/FAIL + per-check detail
```

Deep dive: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) ·
[docs/API.md](docs/API.md)

## Quickstart

```bash
# Core: nothing to install (Python 3.11+ stdlib only)
PYTHONPATH=src python -m eval_observatory demo
PYTHONPATH=src python -m unittest discover -s tests -v   # 39 tests, offline

# Or via Make
make demo        # seed → baseline vs regressed → gate
make test
make benchmark   # local timings on your machine
make report      # Markdown eval report

# Optional HTTP API
pip install -r requirements.txt
PYTHONPATH=src uvicorn app.main:app --reload   # OpenAPI at /docs
# or: docker build -t agent-eval-observatory . && docker run -p 8000:8000 agent-eval-observatory
```

## Demo output

Real output from `python -m eval_observatory demo` on the synthetic seed data
(trace IDs vary per run):

```text
=== Agent Eval Observatory — offline demo (synthetic seed data) ===
Baseline : pass_rate=100.0% mean=1.0
Candidate: pass_rate=0.0% mean=0.2138
Regression: {'baseline_mean': 1.0, 'candidate_mean': 0.2138, 'delta': -0.7862, 'regressed': True, 'verdict': 'REGRESSION'}
Gate verdict: FAIL
  [FAIL] min_pass_rate: pass_rate 0.0 >= 0.8
  [FAIL] max_mean_drop: mean_score drop 0.7862 <= 0.02 (1.0 -> 0.2138)
  [FAIL] max_pass_rate_drop: pass_rate drop 1.0 <= 0.05
  [FAIL] max_mean_latency_ms: mean latency 2350.0ms <= 2000ms
  [FAIL] max_total_cost_usd: total cost $0.055 <= $0.05
  [FAIL] min_scorer_mean:hallucination: hallucination mean 0.4028 >= 0.6
Analytics: traces=8 error_rate=12.5% p95=2293.0ms total_cost=$0.0145
Timeline : slowest span 'llm_call' of 3 spans, unaccounted 0.0ms
Dataset diff v1->v2: added ['What is the capital of Japan?'], removed 1, unchanged 5
```

The regressed candidate answers "London … founded in 1842" for the capital of
France, gets the arithmetic wrong, and is slower and pricier — every gate
check catches a different facet of that.

## Python API in 20 lines

```python
from eval_observatory import ObservatoryService, Settings, GoldenCase
from eval_observatory.services import GateConfig

service = ObservatoryService(settings=Settings(db_path="observatory.db"))
service.ingest("support-bot", "capital of France?", "Paris …", latency_ms=420,
               cost_usd=0.0011, tokens=64)
service.create_dataset("support-qa", [
    GoldenCase("capital of France?", "Paris is the capital of France.",
               must_contain=["Paris"])])
run = service.evaluate("support-qa",
    {"capital of France?": {"output": "Paris is the capital of France.",
                            "latency_ms": 420, "cost_usd": 0.0011}},
    scorer_names=["exact", "contains", "similarity",
                  "hallucination", "latency", "cost"])
gate = service.gate(run, baseline_run, GateConfig(min_pass_rate=0.8,
                                                  max_mean_latency_ms=2000))
print(run.summary(), gate.verdict)   # gate.verdict == "PASS" | "FAIL"
```

More: [`examples/demo.py`](examples/demo.py) ·
[`examples/ci_gate.py`](examples/ci_gate.py) ·
[`examples/sqlite_persistence.py`](examples/sqlite_persistence.py)

## HTTP API

| Method & path | Purpose |
|---|---|
| `GET /health` | Status, version, trace count, dataset versions |
| `POST /traces` | Ingest a trace (optional spans) |
| `GET /traces/{id}/timeline` | Ordered spans, gaps, slowest span |
| `GET /analytics?app_name=` | Error rate, latency percentiles, cost, tokens |
| `POST /datasets` · `GET /datasets` · `GET /datasets/{name}` | Versioned golden datasets |
| `GET /datasets/{name}/diff?from_version=&to_version=` | Added/removed/changed cases |
| `POST /evaluate` | Score outputs against a dataset version |
| `GET /runs` · `GET /runs/{id}` · `GET /runs/{id}/report.md` | Eval runs + Markdown report |
| `POST /gate` | Regression gate vs optional baseline |

```bash
curl -X POST localhost:8000/traces -H 'Content-Type: application/json' \
  -d '{"app":"chatbot","input":"hi","output":"hello","latency_ms":120}'
curl localhost:8000/analytics
```

## Benchmark (honest, local)

`python scripts/benchmark.py` — one run on the development machine
(Python 3.12); numbers vary by hardware and are **not** production claims:

| Backend | Ingest 2,000 traces | Eval 500 cases × 6 scorers | Analytics (2,000 traces) |
|---|---|---|---|
| In-memory | 0.017s (~118k/s) | 0.019s | 0.004s |
| SQLite (`:memory:`) | 0.057s (~35k/s) | 0.039s | 0.022s |

Eval pass rate on the synthetic benchmark set: 1.0 (outputs match expected
by construction — it measures throughput, not model quality).

## Engineering decisions

- **Stdlib-only core.** Evaluation logic must run anywhere CI runs; FastAPI
  is an optional adapter that imports cleanly when absent
  (`FASTAPI_AVAILABLE`), so compile checks never need the web stack.
- **Layered, injected dependencies.** Models → scorers → repository →
  services → adapters. Business rules live only in `ObservatoryService`;
  storage and HTTP never leak into them, which is why 39 tests run offline
  in well under a second.
- **Immutable datasets, hashed runs.** Overwriting a dataset version with
  different content raises `StorageError`; every run records the dataset
  content hash, making results auditable after the fact.
- **Quality ≠ operational.** Latency/cost scorers never enter the composite
  score; they are enforced through gates. Fast and wrong still fails.
- **Fail-closed gates.** A check that needs missing data fails loudly
  instead of passing silently — the only safe default for CI.
- **Backwards compatibility.** The original `Observatory` facade
  (`ingest/add_golden/evaluate/regression/analytics` returning dicts) still
  works unchanged on top of the service layer, and its original tests pass
  unmodified.

## Security & evaluation honesty

- No API keys, no network calls, no telemetry in the core. Demo/seed data is
  synthetic and labelled as such in CLI output, reports and assets.
- Input size is capped (`EVAL_OBS_MAX_TEXT_CHARS`), all numeric inputs are
  validated, and domain errors map to HTTP 400/404 without stack traces.
- The hallucination scorer is a **heuristic grounding signal** (unsupported
  words/numbers vs expected + context + input), not a factuality guarantee;
  paraphrases with new vocabulary score lower. It is one signal among
  several and the caveat ships inside every exported report.
- No hosted deployment, users, traffic or accuracy claims are made anywhere
  in this repo. Benchmarks are local micro-benchmarks; re-run them on your
  hardware.

## Project structure

```text
src/eval_observatory/
  models.py        traces/spans, datasets, runs, gates (validated dataclasses)
  scorers.py       exact/contains/similarity/hallucination/latency/cost
  storage.py       Repository protocol: in-memory + SQLite
  services.py      ingest, timeline, analytics, versioning, evaluate, gates
  report.py        JSON + Markdown export
  seed.py          deterministic synthetic demo data
  cli.py           demo/gate/report/analytics/datasets/benchmark
  config.py errors.py logging_setup.py core.py (compat facade)
app/main.py        optional FastAPI adapter
examples/          demo, CI gate, SQLite persistence
scripts/           benchmark.py, generate_assets.py
assets/            dashboard.svg, architecture.svg (locally generated)
docs/              ARCHITECTURE.md, API.md
tests/             39 offline unittest tests
Makefile Dockerfile .github/workflows/ci.yml
```

## Testing & CI

```bash
make test        # 39 tests: scorers, services, storage, reports, CLI, API import
make compile     # byte-compile everything
```

CI (`.github/workflows/ci.yml`) runs the suite on Python 3.11 + 3.12 with
**zero third-party packages**, smoke-tests the demo, asserts gate exit codes
(good → 0, regressed → 1), runs a benchmark smoke test, and separately
verifies the FastAPI layer with `requirements.txt` installed.

## Roadmap

- LLM-as-judge and embedding scorers behind the existing `Scorer` protocol
- Postgres/ClickHouse `Repository` implementation for multi-service traces
- Alerting on error-rate / cost / latency spikes; per-version dashboards
- Dataset import/export (JSONL) and sampling from production traces

---

Built by [Rishi Jaishankar Jayapriya](https://github.com/rishijaishankarjayapriya)
— AI/ML Engineer (GenAI, LangChain/LangGraph, RAG, FastAPI).
Original portfolio project, built independently. MIT licensed.
