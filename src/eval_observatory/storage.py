"""Persistence abstraction: one Repository protocol, two implementations.

``InMemoryRepository`` for tests/demos, ``SQLiteRepository`` (stdlib
``sqlite3``) for durable local storage. Payloads are stored as JSON with
indexed key columns, so schema evolution stays cheap while lookups by
app / dataset / run remain indexed. Swap in Postgres/ClickHouse later by
implementing the same protocol — services never see SQL.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from typing import Protocol

from .errors import NotFoundError, StorageError
from .models import Dataset, EvalRun, Trace


class Repository(Protocol):
    def add_trace(self, trace: Trace) -> Trace: ...
    def get_trace(self, trace_id: str) -> Trace: ...
    def list_traces(self, app: str | None = None, limit: int | None = None) -> list[Trace]: ...
    def save_dataset(self, dataset: Dataset) -> Dataset: ...
    def get_dataset(self, name: str, version: str | None = None) -> Dataset: ...
    def list_dataset_versions(self, name: str) -> list[str]: ...
    def list_datasets(self) -> list[dict]: ...
    def save_run(self, run: EvalRun) -> EvalRun: ...
    def get_run(self, run_id: str) -> EvalRun: ...
    def list_runs(self, dataset_name: str | None = None) -> list[EvalRun]: ...
    def close(self) -> None: ...


def _version_key(version: str) -> tuple:
    """Sort 'v2' < 'v10' and '1.2' < '1.10' numerically where possible."""
    parts = version.lstrip("vV").split(".")
    return tuple(int(p) if p.isdigit() else p for p in parts)


class InMemoryRepository:
    def __init__(self) -> None:
        self._traces: dict[str, Trace] = {}
        self._datasets: dict[tuple[str, str], Dataset] = {}
        self._runs: dict[str, EvalRun] = {}
        self._lock = threading.Lock()

    def add_trace(self, trace):
        with self._lock:
            self._traces[trace.trace_id] = trace
        return trace

    def get_trace(self, trace_id):
        try:
            return self._traces[trace_id]
        except KeyError:
            raise NotFoundError(f"trace {trace_id!r} not found") from None

    def list_traces(self, app=None, limit=None):
        rows = sorted(self._traces.values(), key=lambda t: t.ts)
        if app is not None:
            rows = [t for t in rows if t.app == app]
        return rows[-limit:] if limit else rows

    def save_dataset(self, dataset):
        key = (dataset.name, dataset.version)
        with self._lock:
            existing = self._datasets.get(key)
            if existing and existing.content_hash != dataset.content_hash:
                raise StorageError(
                    f"dataset {dataset.name}@{dataset.version} already exists with "
                    "different content; bump the version instead of mutating history")
            self._datasets[key] = dataset
        return dataset

    def get_dataset(self, name, version=None):
        versions = self.list_dataset_versions(name)
        if not versions:
            raise NotFoundError(f"dataset {name!r} not found")
        version = version or versions[-1]
        try:
            return self._datasets[(name, version)]
        except KeyError:
            raise NotFoundError(f"dataset {name!r} version {version!r} not found") from None

    def list_dataset_versions(self, name):
        return sorted((v for (n, v) in self._datasets if n == name), key=_version_key)

    def list_datasets(self):
        return [{"name": d.name, "version": d.version, "cases": len(d.cases),
                 "content_hash": d.content_hash}
                for d in sorted(self._datasets.values(),
                                key=lambda d: (d.name, _version_key(d.version)))]

    def save_run(self, run):
        with self._lock:
            self._runs[run.run_id] = run
        return run

    def get_run(self, run_id):
        try:
            return self._runs[run_id]
        except KeyError:
            raise NotFoundError(f"run {run_id!r} not found") from None

    def list_runs(self, dataset_name=None):
        rows = sorted(self._runs.values(), key=lambda r: r.created_at)
        return [r for r in rows if dataset_name is None or r.dataset_name == dataset_name]

    def close(self):
        pass


_SCHEMA = """
CREATE TABLE IF NOT EXISTS traces (
  trace_id TEXT PRIMARY KEY, app TEXT NOT NULL, ts REAL NOT NULL, payload TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_traces_app_ts ON traces(app, ts);
CREATE TABLE IF NOT EXISTS datasets (
  name TEXT NOT NULL, version TEXT NOT NULL, content_hash TEXT NOT NULL,
  created_at REAL NOT NULL, payload TEXT NOT NULL, PRIMARY KEY (name, version));
CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY, dataset_name TEXT NOT NULL,
  created_at REAL NOT NULL, payload TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_runs_dataset ON runs(dataset_name, created_at);
"""


class SQLiteRepository:
    """Durable local store. ``path=':memory:'`` works for tests."""

    def __init__(self, path: str = "observatory.db") -> None:
        self.path = path
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    def _execute(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            cur = self._conn.execute(sql, params)
            rows = cur.fetchall()
            self._conn.commit()
            return rows

    def add_trace(self, trace):
        self._execute("INSERT OR REPLACE INTO traces VALUES (?,?,?,?)",
                      (trace.trace_id, trace.app, trace.ts, json.dumps(trace.to_dict())))
        return trace

    def get_trace(self, trace_id):
        rows = self._execute("SELECT payload FROM traces WHERE trace_id=?", (trace_id,))
        if not rows:
            raise NotFoundError(f"trace {trace_id!r} not found")
        return Trace.from_dict(json.loads(rows[0]["payload"]))

    def list_traces(self, app=None, limit=None):
        sql, params = "SELECT payload FROM traces", ()
        if app is not None:
            sql, params = sql + " WHERE app=?", (app,)
        sql += " ORDER BY ts ASC"
        if limit:
            sql, params = sql + " LIMIT ?", params + (limit,)
        return [Trace.from_dict(json.loads(r["payload"])) for r in self._execute(sql, params)]

    def save_dataset(self, dataset):
        rows = self._execute(
            "SELECT content_hash FROM datasets WHERE name=? AND version=?",
            (dataset.name, dataset.version))
        if rows and rows[0]["content_hash"] != dataset.content_hash:
            raise StorageError(
                f"dataset {dataset.name}@{dataset.version} already exists with "
                "different content; bump the version instead of mutating history")
        self._execute("INSERT OR REPLACE INTO datasets VALUES (?,?,?,?,?)",
                      (dataset.name, dataset.version, dataset.content_hash,
                       dataset.created_at, json.dumps(dataset.to_dict())))
        return dataset

    def get_dataset(self, name, version=None):
        versions = self.list_dataset_versions(name)
        if not versions:
            raise NotFoundError(f"dataset {name!r} not found")
        version = version or versions[-1]
        rows = self._execute("SELECT payload FROM datasets WHERE name=? AND version=?",
                             (name, version))
        if not rows:
            raise NotFoundError(f"dataset {name!r} version {version!r} not found")
        return Dataset.from_dict(json.loads(rows[0]["payload"]))

    def list_dataset_versions(self, name):
        rows = self._execute("SELECT version FROM datasets WHERE name=?", (name,))
        return sorted((r["version"] for r in rows), key=_version_key)

    def list_datasets(self):
        rows = self._execute("SELECT payload FROM datasets")
        datasets = [Dataset.from_dict(json.loads(r["payload"])) for r in rows]
        return [{"name": d.name, "version": d.version, "cases": len(d.cases),
                 "content_hash": d.content_hash}
                for d in sorted(datasets, key=lambda d: (d.name, _version_key(d.version)))]

    def save_run(self, run):
        self._execute("INSERT OR REPLACE INTO runs VALUES (?,?,?,?)",
                      (run.run_id, run.dataset_name, run.created_at,
                       json.dumps(run.to_dict())))
        return run

    def get_run(self, run_id):
        rows = self._execute("SELECT payload FROM runs WHERE run_id=?", (run_id,))
        if not rows:
            raise NotFoundError(f"run {run_id!r} not found")
        return EvalRun.from_dict(json.loads(rows[0]["payload"]))

    def list_runs(self, dataset_name=None):
        if dataset_name is None:
            rows = self._execute("SELECT payload FROM runs ORDER BY created_at ASC")
        else:
            rows = self._execute(
                "SELECT payload FROM runs WHERE dataset_name=? ORDER BY created_at ASC",
                (dataset_name,))
        return [EvalRun.from_dict(json.loads(r["payload"])) for r in rows]

    def close(self):
        with self._lock:
            self._conn.close()
