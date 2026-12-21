# Architecture

Agent Eval Observatory is a layered, offline-first Python package. The core
has **zero third-party dependencies**; FastAPI is an optional adapter.

![Architecture](../assets/architecture.svg)

## Layers

| Layer | Module(s) | Responsibility |
|---|---|---|
| Domain models | `models.py` | `Trace`/`Span`, `GoldenCase`, `Dataset`, `EvalRun`, `GateResult` — validated dataclasses with lossless `to_dict`/`from_dict` |
| Scorers | `scorers.py` | One `Scorer` protocol: exact, contains, similarity, hallucination heuristic (quality) + latency, cost (operational) |
| Persistence | `storage.py` | `Repository` protocol with `InMemoryRepository` and `SQLiteRepository` (JSON payloads + indexed key columns) |
| Services | `services.py` | All business rules: ingest, timeline, analytics, dataset versioning/diff, evaluation, regression gates |
| Reporting | `report.py` | JSON + Markdown export of runs, gates and analytics |
| Seed | `seed.py` | Deterministic synthetic demo data (labelled synthetic everywhere) |
| Adapters | `cli.py`, `app/main.py`, `core.py` | CLI, optional FastAPI app, and the backwards-compatible `Observatory` facade |
| Cross-cutting | `config.py`, `errors.py`, `logging_setup.py` | `Settings` from `EVAL_OBS_*` env vars, typed errors, structured logging |

Adapters never contain business rules; services never see SQL or HTTP.
That is what makes the whole system testable offline in milliseconds.

## Key design decisions

- **Immutable, content-hashed datasets.** A dataset version, once saved,
  cannot be overwritten with different content (`StorageError`). Every eval
  run records the dataset name, version *and* SHA-256 content hash, so a
  result is always reproducible against the exact cases that produced it.
- **Quality vs operational scorers.** Exact/contains/similarity/hallucination
  feed the composite case score. Latency and cost are reported and gated
  separately — a fast, cheap, wrong answer can never buy a pass.
- **Gates fail closed.** If a gate check needs data that was not supplied
  (e.g. no latency), the check fails instead of silently passing.
- **Heuristic honesty.** The hallucination scorer flags *unsupported* words
  and numbers relative to expected output + context + input. It is a
  grounding signal for review, not a factuality guarantee, and says so in
  every exported report. An LLM-as-judge scorer can implement the same
  protocol where a provider key is available.
- **Percentiles by linear interpolation** (numpy's default method), not
  nearest-rank, so p95 is stable on small trace sets.

## Data flow

```mermaid
sequenceDiagram
    participant App as Agent app
    participant API as CLI / FastAPI
    participant Svc as ObservatoryService
    participant Repo as Repository (memory/SQLite)
    App->>API: POST /traces (latency, cost, spans)
    API->>Svc: ingest(...)
    Svc->>Repo: add_trace
    App->>API: POST /evaluate (dataset, outputs)
    API->>Svc: evaluate(...)
    Svc->>Repo: get_dataset(name, version)
    Svc->>Svc: run scorers, composite, pass/fail
    Svc->>Repo: save_run
    App->>API: POST /gate (candidate vs baseline)
    API->>Svc: gate(...)
    Svc-->>App: PASS/FAIL + per-check detail (CI exit code)
```

## Scaling path (not implemented, by design)

The `Repository` protocol is the seam: a Postgres/ClickHouse implementation,
an LLM-as-judge scorer, and alerting on error-rate/cost spikes slot in
without touching services or adapters. Nothing in this repo claims hosted
scale, real users, or production traffic.
