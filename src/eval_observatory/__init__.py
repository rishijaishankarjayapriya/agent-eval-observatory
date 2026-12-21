"""Agent Eval Observatory — offline-first evaluation & observability for LLM agents."""
from .config import Settings
from .core import Observatory
from .errors import (EmptyDatasetError, NotFoundError, ObservatoryError,
                     StorageError, ValidationError)
from .models import Dataset, EvalRun, GateResult, GoldenCase, Span, Trace
from .services import GateConfig, ObservatoryService
from .storage import InMemoryRepository, SQLiteRepository

__version__ = "1.0.0"

__all__ = [
    "Dataset", "EmptyDatasetError", "EvalRun", "GateConfig", "GateResult",
    "GoldenCase", "InMemoryRepository", "NotFoundError", "Observatory",
    "ObservatoryError", "ObservatoryService", "SQLiteRepository", "Settings",
    "Span", "StorageError", "Trace", "ValidationError", "__version__",
]
