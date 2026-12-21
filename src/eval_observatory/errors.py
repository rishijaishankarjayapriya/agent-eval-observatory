"""Typed errors. ValidationError subclasses ValueError for backwards compatibility."""
from __future__ import annotations


class ObservatoryError(Exception):
    """Base class for all domain errors."""


class ValidationError(ObservatoryError, ValueError):
    """Caller supplied invalid data (negative latency, bad threshold, ...)."""


class NotFoundError(ObservatoryError, KeyError):
    """Requested trace / dataset / run does not exist."""


class EmptyDatasetError(ValidationError):
    """Evaluation was attempted against a dataset with no cases."""


class StorageError(ObservatoryError):
    """Persistence layer failure (e.g. duplicate dataset version)."""
