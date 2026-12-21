"""Optional FastAPI adapter over ObservatoryService.

The core package is stdlib-only; this module imports cleanly even when
FastAPI is not installed (``app`` is then ``None`` and ``FASTAPI_AVAILABLE``
is False), so compile checks and offline tests never require the web stack.
Install ``requirements.txt`` and run: ``uvicorn app.main:app --reload``.
"""
from __future__ import annotations

from eval_observatory import __version__
from eval_observatory.config import Settings
from eval_observatory.errors import NotFoundError, ValidationError
from eval_observatory.logging_setup import configure_logging
from eval_observatory.report import run_to_markdown
from eval_observatory.services import GateConfig, ObservatoryService

try:
    from fastapi import FastAPI, HTTPException, Response
    from pydantic import BaseModel, Field

    FASTAPI_AVAILABLE = True
except ImportError:  # pragma: no cover - exercised only without fastapi
    FASTAPI_AVAILABLE = False

if FASTAPI_AVAILABLE:
    _settings = Settings.from_env()
    configure_logging(_settings.log_level, _settings.log_json)
    service = ObservatoryService(settings=_settings)

    app = FastAPI(
        title="Agent Eval Observatory", version=__version__,
        description="Trace ingestion, versioned golden-dataset evals, "
                    "regression gates, latency/cost/error analytics.")

    class SpanIn(BaseModel):
        name: str
        start_offset_ms: float = Field(default=0.0, ge=0)
        duration_ms: float = Field(default=0.0, ge=0)
        status: str = "ok"
        attributes: dict = {}

    class TraceIn(BaseModel):
        app: str
        input: str
        output: str
        latency_ms: float = Field(ge=0)
        cost_usd: float = Field(default=0.0, ge=0)
        error: str | None = None
        tokens: int = Field(default=0, ge=0)
        model: str | None = None
        app_version: str | None = None
        metadata: dict = {}
        spans: list[SpanIn] = []

    class CaseIn(BaseModel):
        input: str
        expected_output: str
        tags: list[str] = []
        must_contain: list[str] = []
        context: str = ""

    class DatasetIn(BaseModel):
        name: str
        cases: list[CaseIn]
        version: str | None = None
        description: str = ""

    class EvalIn(BaseModel):
        dataset: str
        outputs: dict[str, str | dict]
        version: str | None = None
        threshold: float | None = Field(default=None, ge=0, le=1)
        scorers: list[str] | None = None
        label: str = ""

    class GateIn(BaseModel):
        candidate_run_id: str
        baseline_run_id: str | None = None
        min_pass_rate: float | None = 0.8
        max_mean_drop: float | None = 0.02
        max_mean_latency_ms: float | None = None
        max_total_cost_usd: float | None = None
        min_scorer_means: dict[str, float] = {}

    def _guard(fn):
        try:
            return fn()
        except NotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValidationError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/health")
    def health():
        return {"status": "ok", "version": __version__,
                "traces": len(service.repo.list_traces()),
                "datasets": service.repo.list_datasets()}

    @app.post("/traces", status_code=201)
    def ingest(t: TraceIn):
        return _guard(lambda: service.ingest(
            t.app, t.input, t.output, t.latency_ms, cost_usd=t.cost_usd,
            error=t.error, tokens=t.tokens, model=t.model,
            app_version=t.app_version, metadata=t.metadata,
            spans=[s.model_dump() for s in t.spans]).to_dict())

    @app.get("/traces/{trace_id}")
    def get_trace(trace_id: str):
        return _guard(lambda: service.repo.get_trace(trace_id).to_dict())

    @app.get("/traces/{trace_id}/timeline")
    def timeline(trace_id: str):
        return _guard(lambda: service.trace_timeline(trace_id))

    @app.get("/analytics")
    def analytics(app_name: str | None = None):
        return service.analytics(app=app_name)

    @app.post("/datasets", status_code=201)
    def create_dataset(d: DatasetIn):
        return _guard(lambda: service.create_dataset(
            d.name, [c.model_dump() for c in d.cases],
            version=d.version, description=d.description).to_dict())

    @app.get("/datasets")
    def list_datasets():
        return service.repo.list_datasets()

    @app.get("/datasets/{name}")
    def get_dataset(name: str, version: str | None = None):
        return _guard(lambda: service.repo.get_dataset(name, version).to_dict())

    @app.get("/datasets/{name}/diff")
    def diff_dataset(name: str, from_version: str, to_version: str):
        return _guard(lambda: service.diff_datasets(name, from_version, to_version))

    @app.post("/evaluate", status_code=201)
    def evaluate(e: EvalIn):
        return _guard(lambda: service.evaluate(
            e.dataset, e.outputs, version=e.version, threshold=e.threshold,
            scorer_names=e.scorers, label=e.label).to_dict())

    @app.get("/runs")
    def list_runs(dataset: str | None = None):
        return [r.summary() for r in service.repo.list_runs(dataset)]

    @app.get("/runs/{run_id}")
    def get_run(run_id: str):
        return _guard(lambda: service.repo.get_run(run_id).to_dict())

    @app.get("/runs/{run_id}/report.md")
    def run_report(run_id: str):
        run = _guard(lambda: service.repo.get_run(run_id))
        return Response(run_to_markdown(run, analytics=service.analytics()),
                        media_type="text/markdown")

    @app.post("/gate")
    def gate(g: GateIn):
        def _run():
            candidate = service.repo.get_run(g.candidate_run_id)
            baseline = (service.repo.get_run(g.baseline_run_id)
                        if g.baseline_run_id else None)
            config = GateConfig(min_pass_rate=g.min_pass_rate,
                                max_mean_drop=g.max_mean_drop,
                                max_mean_latency_ms=g.max_mean_latency_ms,
                                max_total_cost_usd=g.max_total_cost_usd,
                                min_scorer_means=g.min_scorer_means)
            return service.gate(candidate, baseline, config).to_dict()
        return _guard(_run)

else:  # pragma: no cover
    app = None
    service = None
